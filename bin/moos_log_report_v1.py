#!/usr/bin/env python3
import argparse
import csv
import html
import json
import math
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def key(value):
    return str(Path(value).expanduser().resolve())


def index_logs(document):
    result = {}
    for log in document["logs"]:
        name = key(log["source_alog"])
        if name in result:
            raise ValueError(f"重複來源日誌：{name}")
        result[name] = log
    return result


def number(value):
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("統計數值不可為布林值")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("統計資料包含非有限數值")
    return value


def scaled(value, divisor):
    value = number(value)
    return None if value is None else value / divisor


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--batch-summary", required=True, type=Path)
    p.add_argument("--contact-summary", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--activity-label", default="activity flag")
    p.add_argument(
        "--coordinate-screen-halfwidth-m", type=float, default=50000
    )
    a = p.parse_args()

    width = a.coordinate_screen_halfwidth_m
    if not math.isfinite(width) or width <= 0:
        raise ValueError("座標篩查半寬必須為正有限數值")

    batch_path = a.batch_summary.expanduser().resolve()
    contact_path = a.contact_summary.expanduser().resolve()
    root = batch_path.parent

    batch = read(batch_path)
    baseline = index_logs(batch)
    contact_doc = read(contact_path)
    contacts = index_logs(contact_doc)

    if set(baseline) != set(contacts):
        raise ValueError("導航與事件資料的來源日誌集合不同")

    event_path = Path(
        contact_doc["source_summary"]
    ).expanduser().resolve()
    event_doc = read(event_path)

    if set(index_logs(event_doc)) != set(baseline):
        raise ValueError("模式事件來源集合不同")

    quality_path, quality = None, {}
    candidates = sorted(
        root.glob("quality_report*.json"),
        key=lambda f: f.stat().st_mtime_ns,
        reverse=True,
    )

    for candidate in candidates:
        document = read(candidate)
        if key(document.get("source_batch_summary", "")) == str(batch_path):
            quality = index_logs(document)
            if set(quality) != set(baseline):
                raise ValueError("品質報告來源日誌集合不完整")
            quality_path = candidate
            break

    report = dict(
        schema_version=1,
        sources=dict(
            batch_summary=str(batch_path),
            contact_summary=str(contact_path),
            mode_summary=str(event_path),
            quality_report=str(quality_path) if quality_path else None,
        ),
        analysis_settings=dict(
            activity_label=a.activity_label,
            coordinate_screen_halfwidth_m=width,
            inactive_modes=event_doc.get("inactive_modes"),
        ),
        definitions={
            "group":
                "資料夾是紀錄組，尚非已確認的獨立實驗邊界。",
            "distance":
                "座標取樣折線原始計算值；不跨越超過分析設定的"
                "缺資料間隔，尚未驗證為真實航程。",
            "activity":
                "指定旗標有效期間的觀測累積時間，不等於已確認的"
                "有效作業時間；不跨船加總為團隊任務時間。",
            "area":
                "座標外接矩形範圍，不是實際掃描覆蓋面積。",
            "events":
                "合併後模式區間依各船自身日誌統計；"
                "不跨船加總成唯一遭遇。",
            "quality":
                "品質門檻及座標方框是分析參考；"
                "未觸發不代表定位正確。",
            "unknown":
                "JSON null、CSV及畫面 NR 都表示尚無可確認數值；"
                "0 保留為觀測統計零值。",
        },
        logs=[],
    )

    for source, log in baseline.items():
        folder = Path(log["output_folder"]).expanduser().resolve()
        if not folder.is_relative_to(root):
            raise ValueError("導航輸出目錄不在批次內")

        metrics_path = folder / "metrics.json"
        m = read(metrics_path)
        if key(m["source_alog"]) != source:
            raise ValueError("metrics.json 來源不符")

        q = quality.get(source, {})
        c = contacts[source]
        issues = list(q.get("issues", []))
        warnings = list(m.get("quality", {}).get("warnings", []))

        if source not in quality:
            issues.append("quality_report_missing")

        bbox = m.get("track_bbox") or {}
        bounds = [
            number(bbox.get(name))
            for name in ["xmin_m", "xmax_m", "ymin_m", "ymax_m"]
        ]
        if any(v is not None and abs(v) > width for v in bounds):
            issues.append("coordinates_outside_configured_screening_square")

        if any(
            e.get("right_censored")
            for e in m.get("activity_intervals", [])
        ):
            warnings.append("activity_interval_right_censored")

        status = (
            "review_required"
            if issues or warnings
            or q.get("screening_status") == "review_required"
            else "screening_passed"
        )

        item = dict(
            recording_group=log["recording_group"],
            community=log["community"],
            recorded_hours=scaled(m.get("recorded_duration_moos_s"), 3600),
            raw_gap_limited_track_km=scaled(
                m.get("gap_limited_polyline_m"), 1000
            ),
            activity_observed_minutes=scaled(
                m.get("activity_observed_duration_moos_s"), 60
            ),
            raw_activity_track_km=scaled(
                m.get("activity_gap_limited_polyline_m"), 1000
            ),
            activity_bbox_rectangle_km2=scaled(
                (m.get("activity_bbox") or {}).get("rectangle_area_m2"),
                1000000,
            ),
            raw_mode_episode_count=c["raw_mode_episode_count"],
            merged_mode_interval_count=c[
                "overlap_merged_mode_interval_count"
            ],
            encounter_count=None,
            actual_avoidance_maneuver_count=None,
            confirmed_actual_track_km=None,
            confirmed_effective_work_minutes=None,
            confirmed_covered_area_km2=None,
            review_status=status,
            quality_issues=sorted(set(issues)),
            warnings=warnings,
            navigation_coverage_fraction=q.get(
                "navigation_coverage_fraction_of_record"
            ),
            source_alog=source,
            metrics_path=str(metrics_path),
            contacts=c["contacts"],
        )
        report["logs"].append(item)

    output = a.output.expanduser().resolve()
    for source in baseline:
        if output.is_relative_to(Path(source).parent):
            raise ValueError("報告不可放進原始日誌目錄")

    output.mkdir(parents=True, exist_ok=False)
    (output / "summary.json").write_text(
        json.dumps(
            report, ensure_ascii=False, indent=2, allow_nan=False
        ) + "\n",
        encoding="utf-8",
    )

    columns = [
        ("recording_group", "紀錄組"),
        ("community", "船隻"),
        ("recorded_hours", "紀錄時長(h)"),
        ("raw_gap_limited_track_km", "待驗證折線(km)"),
        ("activity_observed_minutes", "旗標時間(min)"),
        ("raw_activity_track_km", "旗標期間折線(km)"),
        ("activity_bbox_rectangle_km2", "旗標期間矩形範圍(km²)"),
        ("merged_mode_interval_count", "合併模式區間"),
        ("encounter_count", "實際遭遇次數"),
        ("actual_avoidance_maneuver_count", "實際避碰動作次數"),
        ("review_status", "品質狀態"),
        ("quality_issues", "品質註記"),
        ("source_alog", "來源日誌"),
    ]

    with (output / "summary.csv").open(
        "x", encoding="utf-8-sig", newline=""
    ) as f:
        writer = csv.writer(f)
        writer.writerow([label for _, label in columns])

        for row in report["logs"]:
            values = []
            for field, _ in columns:
                value = row.get(field)
                if isinstance(value, list):
                    value = " | ".join(map(str, value))
                if value is None:
                    value = "NR"
                if isinstance(value, str) and value.startswith(
                    ("=", "+", "-", "@")
                ):
                    value = "'" + value
                values.append(value)
            writer.writerow(values)

    def display(value):
        if value is None:
            return "NR"
        if isinstance(value, float):
            return f"{value:.3f}"
        if isinstance(value, list):
            value = " | ".join(map(str, value))
        if value == "review_required":
            value = "需核對"
        if value == "screening_passed":
            value = "篩查未觸發；仍待定位驗證"
        return html.escape(str(value))

    visible = columns[:-1]
    rows = "".join(
        "<tr>" + "".join(
            "<td>" + display(log.get(field)) + "</td>"
            for field, _ in visible
        ) + "</tr>"
        for log in report["logs"]
    )
    definitions = "".join(
        "<li>" + html.escape(text) + "</li>"
        for text in report["definitions"].values()
    )

    page = """<!doctype html><html lang="zh-Hant">
    <meta charset="utf-8"><title>MOOS 日誌整合報告</title>
    <style>
    body{font-family:system-ui,sans-serif;margin:28px;color:#172033}
    table{border-collapse:collapse;font-size:14px}
    th,td{border:1px solid #ccd3dd;padding:9px;vertical-align:top}
    th{background:#e9eef5}
    tbody tr:nth-child(even){background:#f6f8fb}
    .scroll{overflow:auto}li{margin:7px 0}
    </style><h1>MOOS 日誌整合報告</h1>"""

    page += (
        "<p>活動旗標：" + html.escape(a.activity_label)
        + "；座標篩查方框半寬：" + display(width) + " m。</p>"
    )
    page += (
        "<ul>" + definitions
        + '</ul><div class="scroll"><table><thead><tr>'
    )
    page += "".join(
        "<th>" + html.escape(label) + "</th>"
        for _, label in visible
    )
    page += (
        "</tr></thead><tbody>" + rows
        + "</tbody></table></div></html>"
    )
    (output / "report.html").write_text(page, encoding="utf-8")

    for log in report["logs"]:
        print(
            f'{log["recording_group"]} / {log["community"]}: '
            f'{display(log["review_status"])}; '
            f'模式區間={display(log["merged_mode_interval_count"])}'
        )

    print(json.dumps({
        "ok": True,
        "logs": len(report["logs"]),
        "quality_report": str(quality_path) if quality_path else None,
        "report": str(output / "report.html"),
        "summary": str(output / "summary.json"),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
