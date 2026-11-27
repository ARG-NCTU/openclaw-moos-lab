#!/usr/bin/env python3
import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path


def merge_spans(events, gap=0.0):
    spans = []

    for index, event in events:
        start = float(event["start_rel_s"])
        end = event["end_rel_s"]
        if end is None:
            end = event["last_active_report_rel_s"]
        end = float(end)

        if not all(map(math.isfinite, (start, end))) or end < start:
            raise ValueError("事件時間不合法，停止分析")

        spans.append((start, end, index, event))

    spans.sort(key=lambda row: (row[0], row[1], row[2]))
    merged = []

    for start, end, index, event in spans:
        if not merged or start > merged[-1]["end_rel_s"] + gap:
            merged.append(dict(
                start_rel_s=start,
                end_rel_s=end,
                source_episode_indices=[],
                behaviors=[],
                modes=[],
                positive_pwt_observed=False,
                includes_left_censored=False,
                includes_right_censored=False,
                bridged_gap_seconds=0.0,
            ))

        current = merged[-1]
        current["bridged_gap_seconds"] += max(
            0.0, start - current["end_rel_s"]
        )
        current["end_rel_s"] = max(current["end_rel_s"], end)
        current["source_episode_indices"].append(index)

        for field, values in [
            ("behaviors", [event["behavior"]]),
            ("modes", event["modes"]),
        ]:
            current[field] = sorted(
                set(current[field]) | set(values)
            )

        current["positive_pwt_observed"] |= event["positive_pwt_observed"]
        current["includes_left_censored"] |= event["left_censored"]
        current["includes_right_censored"] |= event["right_censored"]

    return merged


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    source = args.input.expanduser().resolve()
    document = json.loads(source.read_text(encoding="utf-8"))

    report = dict(
        schema_version=1,
        source_summary=str(source),
        definitions={
            "scope":
                "同一日誌、發布程式、目標船的模式事件時間聯集；"
                "不跨日誌或雙向船對合併。",
            "primary":
                "主結果只合併重疊或相接的回報區間，"
                "不跨越正時間間隔。",
            "censoring":
                "缺少明確結束時，以最後有效模式回報時間截斷；"
                "保留來源截尾標記。",
            "sensitivity":
                "1 秒及 3 秒間隔僅作敏感度比較，"
                "不作實際遭遇或避碰次數。",
            "counts":
                "結果是去除時間重疊的模式區間數，"
                "仍非實際船對船遭遇或操控次數。",
        },
        logs=[],
    )

    for log in document["logs"]:
        grouped = defaultdict(list)

        for index, event in enumerate(log["episodes"]):
            key = (event["publisher"], event["contact"])
            grouped[key].append((index, event))

        item = dict(
            recording_group=log["recording_group"],
            community=log["community"],
            source_alog=log["source_alog"],
            raw_mode_episode_count=log["mode_episode_count"],
            overlap_merged_mode_interval_count=(
                0 if log["mode_episode_count"] is not None else None
            ),
            encounter_count=None,
            actual_avoidance_maneuver_count=None,
            streams=log["streams"],
            contacts=[],
        )

        for (publisher, contact), events in sorted(grouped.items()):
            primary = merge_spans(events)

            row = dict(
                publisher=publisher,
                contact=contact,
                raw_mode_episode_count=len(events),
                overlap_merged_mode_interval_count=len(primary),
                sensitivity_gap_1s_interval_count=len(
                    merge_spans(events, 1.0)
                ),
                sensitivity_gap_3s_interval_count=len(
                    merge_spans(events, 3.0)
                ),
                intervals=primary,
            )

            item["contacts"].append(row)
            item["overlap_merged_mode_interval_count"] += len(primary)

        report["logs"].append(item)

        before = item["raw_mode_episode_count"]
        after = item["overlap_merged_mode_interval_count"]
        print(
            f'{item["recording_group"]} / {item["community"]}: '
            f'原始模式事件={before if before is not None else "NR"}, '
            f'合併後模式區間={after if after is not None else "NR"}'
        )

        for row in item["contacts"]:
            print(
                f'  {row["contact"]}: '
                f'{row["raw_mode_episode_count"]} → '
                f'{row["overlap_merged_mode_interval_count"]}; '
                f'間隔1秒參考={row["sensitivity_gap_1s_interval_count"]}, '
                f'間隔3秒參考={row["sensitivity_gap_3s_interval_count"]}'
            )

    output = args.output.expanduser().resolve()
    for log in document["logs"]:
        raw_directory = Path(log["source_alog"]).resolve().parent
        if output.is_relative_to(raw_directory):
            raise ValueError("輸出不可放進原始日誌目錄")

    output.mkdir(parents=True, exist_ok=False)

    (output / "summary.json").write_text(
        json.dumps(
            report, ensure_ascii=False, indent=2, allow_nan=False
        ) + "\n",
        encoding="utf-8",
    )

    fields = [
        "recording_group", "community", "publisher", "contact",
        "start_rel_s", "end_rel_s", "behaviors", "modes",
        "positive_pwt_observed",
        "includes_left_censored", "includes_right_censored",
        "source_episode_indices",
    ]

    with (output / "contact_mode_intervals.csv").open(
        "x", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(
            stream, fieldnames=fields, extrasaction="ignore"
        )
        writer.writeheader()

        for log in report["logs"]:
            for contact in log["contacts"]:
                for interval in contact["intervals"]:
                    row = dict(
                        interval,
                        recording_group=log["recording_group"],
                        community=log["community"],
                        publisher=contact["publisher"],
                        contact=contact["contact"],
                    )

                    for field in [
                        "behaviors", "modes", "source_episode_indices"
                    ]:
                        row[field] = "|".join(map(str, row[field]))

                    writer.writerow(row)

    print(json.dumps({
        "ok": True,
        "logs": len(report["logs"]),
        "summary": str(output / "summary.json"),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
