#!/usr/bin/env python3
import argparse
import json
import os
from pathlib import Path

LAB_ROOT = Path(
    os.environ.get(
        "OPENCLAW_MOOS_LAB_ROOT",
        Path.home() / "openclaw-moos-lab",
    )
).expanduser().resolve()

REGISTRY = LAB_ROOT / "config/log_datasets.json"
ALLOWED = {
    "get_log_datasets",
    "get_log_summary",
    "get_log_quality",
    "get_log_contacts",
}


def read_json(path):
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON 根節點必須為物件：{path}")
    return value


def report_path(spec):
    value = spec.get("summary")
    if not isinstance(value, str) or not value:
        raise ValueError("資料集缺少 summary 路徑")

    path = (LAB_ROOT / value).resolve()
    allowed_root = (LAB_ROOT / "imports/moos_logs").resolve()
    if not path.is_relative_to(allowed_root):
        raise ValueError("報告必須位於 imports/moos_logs 內")
    return path


def query(request):
    if not isinstance(request, dict):
        raise ValueError("請求必須為 JSON 物件")

    action = request.get("action")
    if not isinstance(action, str) or action not in ALLOWED:
        raise ValueError("不支援的日誌查詢動作")

    extra = set(request) - {
        "action", "request_id", "dataset", "community",
        "recording_group", "contact", "limit",
    }
    if extra:
        raise ValueError(
            "不支援的查詢欄位：" + ", ".join(sorted(extra))
        )

    datasets = read_json(REGISTRY).get("datasets")
    if not isinstance(datasets, dict) or not datasets:
        raise ValueError("沒有已登錄的日誌資料集")

    if action == "get_log_datasets":
        if set(request) - {"action", "request_id"}:
            raise ValueError("列出資料集不接受篩選欄位")

        return {
            "datasets": [
                dict(
                    dataset_id=name,
                    label=spec.get("label", name),
                    report_available=report_path(spec).is_file(),
                )
                for name, spec in sorted(datasets.items())
            ]
        }

    dataset = request.get("dataset")
    if dataset is None:
        if len(datasets) != 1:
            raise ValueError("請指定 dataset 資料集名稱")
        dataset = next(iter(datasets))

    if not isinstance(dataset, str) or dataset not in datasets:
        raise ValueError("找不到指定資料集")

    limit = request.get("limit", 20)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit 必須為 1～100 的整數")

    filters = {}
    for field in ["community", "recording_group", "contact"]:
        if field in request:
            value = request[field]
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} 必須為非空字串")
            filters[field] = value.strip()

    if "contact" in filters and action != "get_log_contacts":
        raise ValueError("contact 僅適用於目標船模式事件查詢")

    path = report_path(datasets[dataset])
    document = read_json(path)

    if document.get("schema_version") != 1 or not isinstance(
        document.get("logs"), list
    ):
        raise ValueError("整合報告格式不符")

    selected = [
        log for log in document["logs"]
        if (
            "community" not in filters
            or str(log.get("community", "")).lower()
            == filters["community"].lower()
        )
        and (
            "recording_group" not in filters
            or log.get("recording_group")
            == filters["recording_group"]
        )
    ]
    if not selected:
        raise ValueError("沒有符合條件的日誌紀錄")

    common = dict(
        dataset_id=dataset,
        label=datasets[dataset].get("label", dataset),
        summary_path=str(path),
        analysis_settings=document.get("analysis_settings"),
        definitions=document.get("definitions"),
        total_logs=len(document["logs"]),
        matched_logs=len(selected),
        null_means="NR：尚無可確認數值；0 是觀測統計零值。",
    )

    if action == "get_log_summary":
        fields = [
            "recording_group", "community", "recorded_hours",
            "raw_gap_limited_track_km", "activity_observed_minutes",
            "raw_activity_track_km", "activity_bbox_rectangle_km2",
            "raw_mode_episode_count", "merged_mode_interval_count",
            "encounter_count", "actual_avoidance_maneuver_count",
            "confirmed_actual_track_km",
            "confirmed_effective_work_minutes",
            "confirmed_covered_area_km2",
            "review_status", "source_alog",
        ]
        rows = [
            {field: log.get(field) for field in fields}
            for log in selected
        ]

    elif action == "get_log_quality":
        fields = [
            "recording_group", "community", "review_status",
            "quality_issues", "warnings",
            "navigation_coverage_fraction",
            "source_alog", "metrics_path",
        ]
        rows = [
            {field: log.get(field) for field in fields}
            for log in selected
        ]

    else:
        rows = []
        for log in selected:
            for contact in log.get("contacts", []):
                if (
                    "contact" in filters
                    and contact["contact"].lower()
                    != filters["contact"].lower()
                ):
                    continue

                fields = [
                    "publisher", "contact",
                    "raw_mode_episode_count",
                    "overlap_merged_mode_interval_count",
                    "sensitivity_gap_1s_interval_count",
                    "sensitivity_gap_3s_interval_count",
                ]
                row = {
                    field: contact.get(field) for field in fields
                }
                row.update(
                    recording_group=log["recording_group"],
                    community=log["community"],
                    source_alog=log["source_alog"],
                    encounter_count=None,
                    actual_avoidance_maneuver_count=None,
                )
                rows.append(row)

        common["empty_result_meaning"] = (
            "沒有符合條件的模式區間資料，"
            "不代表沒有實際遭遇。"
        )

    common.update(
        rows=rows[:limit],
        total_rows=len(rows),
        returned_rows=min(len(rows), limit),
        truncated=len(rows) > limit,
    )
    return common


def main():
    parser = argparse.ArgumentParser(
        description="Read-only MOOS log queries"
    )
    parser.add_argument("request", help="JSON 查詢物件")
    args = parser.parse_args()
    action = None

    try:
        request = json.loads(args.request)
        if isinstance(request, dict):
            action = request.get("action")
        result = {
            "ok": True,
            "action": action,
            "data": query(request),
        }
    except (ValueError, OSError, KeyError, TypeError) as exc:
        result = {
            "ok": False,
            "action": action,
            "error": str(exc),
        }

    print(json.dumps(
        result, ensure_ascii=False, indent=2, allow_nan=False
    ))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
