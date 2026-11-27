#!/usr/bin/env python3
import argparse
import csv
import json
import math
import re
from collections import defaultdict
from pathlib import Path

PATTERN = re.compile(r"^(COLREGS|COL22)_AVOID_(MODE|PWT)_(.+)$")


def episodes(rows, inactive):
    by_time = defaultdict(set)
    for t, mode in rows:
        by_time[t].add(mode)

    result, current, known_idle = [], None, False

    for t, values in sorted(by_time.items()):
        mode = next(iter(values)) if len(values) == 1 else ""

        if not mode or mode in {"unknown", "nan"}:
            if current:
                current["end_reason"] = "unknown_or_conflicting_mode"
                result.append(current)
                current = None
            known_idle = False

        elif mode in inactive or mode.split(":", 1)[0] in inactive:
            if current:
                current.update(
                    end_rel_s=t,
                    right_censored=False,
                    end_reason="reported_inactive_mode",
                )
                result.append(current)
                current = None
            known_idle = True

        else:
            if current is None:
                current = dict(
                    start_rel_s=t,
                    end_rel_s=None,
                    last_active_report_rel_s=t,
                    left_censored=not known_idle,
                    right_censored=True,
                    end_reason="end_of_mode_reports",
                    modes=[],
                    mode_transitions=[],
                )

            current["last_active_report_rel_s"] = t

            if mode not in current["modes"]:
                current["modes"].append(mode)

            changes = current["mode_transitions"]
            if not changes or changes[-1]["mode"] != mode:
                changes.append({"time_rel_s": t, "mode": mode})

    if current:
        result.append(current)

    return result


def analyze(path, inactive):
    streams = defaultdict(lambda: defaultdict(list))
    weights = defaultdict(list)
    raw_modes = defaultdict(lambda: defaultdict(int))
    unresolved = 0

    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {"time_rel_s", "variable", "source", "value"}
        if not required <= set(reader.fieldnames or []):
            raise ValueError(f"CSV 欄位不符：{path}")

        for row in reader:
            match = PATTERN.fullmatch(row["variable"])
            if not match:
                continue

            family, kind, contact = match.groups()
            source = row["source"].split(":", 2)

            try:
                t = float(row["time_rel_s"])
                if not math.isfinite(t) or len(source) != 3 or not source[2]:
                    raise ValueError()
            except ValueError:
                unresolved += 1
                continue

            # 保留發布程式、行為名稱及目標船，移除迭代編號。
            key = (source[0], source[2], contact.lower())

            if kind == "MODE":
                mode = row["value"].strip().lower()
                streams[key][family].append((t, mode))
                raw_modes[family][mode] += 1
            else:
                try:
                    pwt = float(row["value"])
                    if math.isfinite(pwt):
                        weights[key].append((t, pwt, family))
                except ValueError:
                    unresolved += 1

    all_events, stream_info = [], []

    for key, families in sorted(streams.items()):
        primary = "COLREGS" if "COLREGS" in families else "COL22"
        events = episodes(families[primary], inactive)

        for event in events:
            event.update(
                publisher=key[0],
                behavior=key[1],
                contact=key[2],
                selected_mode_family=primary,
            )

            upper = event["end_rel_s"]
            if upper is None:
                upper = event["last_active_report_rel_s"]

            observed = [
                p for t, p, family in weights[key]
                if event["start_rel_s"] <= t <= upper
            ]
            event["positive_pwt_observed"] = any(p > 0 for p in observed)
            event["pwt_samples_in_observed_span"] = len(observed)
            event["max_reported_pwt_in_observed_span"] = max(
                observed, default=None
            )
            all_events.append(event)

        by_time = defaultdict(set)
        for t, mode in families[primary]:
            by_time[t].add(mode)

        uncertain = sum(
            len(v) != 1 or not next(iter(v))
            or next(iter(v)) in {"unknown", "nan"}
            for v in by_time.values()
        )

        stream_info.append(dict(
            publisher=key[0],
            behavior=key[1],
            contact=key[2],
            selected_mode_family=primary,
            available_families=sorted(families),
            selected_raw_mode_rows=len(families[primary]),
            uncertain_mode_times=uncertain,
            episode_count=len(events),
        ))

    usable = any(
        mode and mode not in {"unknown", "nan"}
        for families in streams.values()
        for _, mode in families[
            "COLREGS" if "COLREGS" in families else "COL22"
        ]
    )

    return dict(
        mode_episode_count=len(all_events) if usable else None,
        unresolved_rows=unresolved,
        raw_mode_values=dict(raw_modes),
        streams=stream_info,
        episodes=all_events,
        encounter_count=None,
        actual_avoidance_maneuver_count=None,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch-summary", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--inactive-modes", default="none,complete")
    args = parser.parse_args()

    summary_path = args.batch_summary.expanduser().resolve()
    root = summary_path.parent
    batch = json.loads(summary_path.read_text(encoding="utf-8"))
    inactive = {
        v.strip().lower()
        for v in args.inactive_modes.split(",") if v.strip()
    }

    inputs = []
    for log in batch["logs"]:
        folder = Path(log["output_folder"]).expanduser().resolve()
        if not folder.is_relative_to(root):
            raise ValueError(f"分析目錄不在批次內：{folder}")

        evidence = folder / "avoidance_evidence.csv"
        if not evidence.is_file():
            raise ValueError(f"缺少證據檔：{evidence}")

        inputs.append((log, evidence))

    report = dict(
        schema_version=1,
        inactive_modes=sorted(inactive),
        definitions={
            "episode":
                "按發布程式、行為與目標船分開統計；連續非排除模式"
                "構成一個事件，事件內模式變化不另計一次。",
            "aliases":
                "同一資料流優先使用 COLREGS MODE；只有缺少"
                "COLREGS 時才使用 COL22，兩者原始模式清單均保留。",
            "span":
                "採用最新回報模式維持至下一次回報的分析假設；"
                "不因訊息間隔自行重置，不延伸最後一筆有效回報。",
            "counts":
                "模式事件不等於實際 encounter 或避碰動作；"
                "不同行為的事件不可直接加總成唯一遭遇次數。",
            "pwt":
                "正優先權僅為行為證據，不代表 Helm 確實採取該動作。",
            "censoring":
                "首次回報已在事件中且無先前排除模式時標示左截尾；"
                "沒有明確結束回報時標示右截尾。",
        },
        logs=[],
    )

    for log, evidence in inputs:
        item = analyze(evidence, inactive)
        item.update(
            recording_group=log.get("recording_group"),
            community=log.get("community"),
            source_alog=log["source_alog"],
        )
        report["logs"].append(item)

        count = item["mode_episode_count"]
        print(
            f'{item["recording_group"]} / {item["community"]}: '
            f'模式事件={count if count is not None else "NR"}, '
            f'未解析列={item["unresolved_rows"]}'
        )

    output = args.output.expanduser().resolve()
    for log, _ in inputs:
        if output.is_relative_to(Path(log["source_alog"]).resolve().parent):
            raise ValueError("輸出不可放進原始日誌目錄")

    output.mkdir(parents=True, exist_ok=False)
    (output / "summary.json").write_text(
        json.dumps(
            report, ensure_ascii=False, indent=2, allow_nan=False
        ) + "\n",
        encoding="utf-8",
    )

    fields = [
        "recording_group", "community", "publisher", "behavior", "contact",
        "start_rel_s", "end_rel_s", "last_active_report_rel_s",
        "left_censored", "right_censored", "modes",
        "positive_pwt_observed", "end_reason",
    ]

    with (output / "mode_episodes.csv").open(
        "x", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(
            stream, fieldnames=fields, extrasaction="ignore"
        )
        writer.writeheader()

        for log in report["logs"]:
            for event in log["episodes"]:
                writer.writerow(dict(
                    event,
                    recording_group=log["recording_group"],
                    community=log["community"],
                    modes="|".join(event["modes"]),
                ))

    print(json.dumps({
        "ok": True,
        "logs": len(inputs),
        "summary": str(output / "summary.json"),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
