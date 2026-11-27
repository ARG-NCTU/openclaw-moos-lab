#!/usr/bin/env python3

import argparse
import json
import math
import re
import sys
from pathlib import Path


def number(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def rounded(value):
    return None if value is None else round(value, 6)


def load_state(run_dir):
    path = run_dir / "state.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def find_alog(run_dir, state):
    if state.get("alog"):
        path = Path(state["alog"]).expanduser()
        if path.is_file():
            return path
    files = sorted(run_dir.glob("MOOSLog_*/*.alog"))
    return files[-1] if files else None


def home_position(run_dir):
    path = run_dir / "alpha.bhv"
    if path.is_file():
        text = path.read_text(encoding="utf-8", errors="ignore")
        block = re.search(
            r"name\s*=\s*waypt_return\b(.*?)(?:\n\s*\}|\Z)",
            text,
            re.IGNORECASE | re.DOTALL,
        )
        if block:
            match = re.search(
                r"^\s*point\s*=\s*([-+0-9.eE]+)\s*,\s*([-+0-9.eE]+)",
                block.group(1),
                re.IGNORECASE | re.MULTILINE,
            )
            if match:
                return float(match.group(1)), float(match.group(2))
    return 0.0, -20.0


def key_values(value):
    result = {}
    for key, raw in re.findall(
        r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*([-+0-9.eE]+)", value
    ):
        parsed = number(raw)
        if parsed is not None:
            result[key.lower()] = parsed
    return result


def parse_alog(path):
    events = []
    nav = {}
    efficiency = {}
    efficiency_summary = {}
    return_odo = None
    warnings = []
    seen = set()

    with path.open("r", encoding="utf-8", errors="ignore") as handle:
        for line in handle:
            fields = line.strip().split(None, 3)
            if len(fields) < 4 or line.lstrip().startswith("%"):
                continue
            stamp_text, variable, source, value = fields
            stamp = number(stamp_text)
            if stamp is None:
                continue
            identity = (stamp_text, variable, source, value)
            if identity in seen:
                continue
            seen.add(identity)

            if variable in {
                "DEPLOY", "RETURN", "MISSION", "SUMMARY", "BHV_WARNING"
            }:
                events.append((stamp, variable, source, value.strip()))
            if variable == "BHV_WARNING" and value not in warnings:
                warnings.append(value)

            nav_names = {
                "NAV_X": "x",
                "NAV_Y": "y",
                "NAV_SPEED": "speed",
                "NAV_HEADING": "heading",
            }
            if variable in nav_names:
                parsed = number(value)
                if parsed is not None:
                    nav.setdefault(stamp, {})[nav_names[variable]] = parsed

            if variable == "WPT_EFF_DIST_ALL" and "waypt_survey" in source:
                efficiency["distance"] = number(value)
            if variable == "WPT_EFF_TIME_ALL" and "waypt_survey" in source:
                efficiency["time"] = number(value)
            if variable == "WPT_EFF_SUMM_ALL" and "waypt_survey" in source:
                efficiency_summary = key_values(value)
            if variable == "WPT_ODO" and "waypt_return" in source:
                return_odo = number(value)

    return events, nav, efficiency, efficiency_summary, return_odo, warnings


def event_time(events, variable, value, after=None):
    matches = [
        stamp for stamp, name, _source, raw in events
        if name == variable
        and raw.lower() == value.lower()
        and (after is None or stamp >= after)
    ]
    return min(matches) if matches else None


def navigation_metrics(nav, start, end, home):
    samples = []
    for stamp in sorted(nav):
        if start is not None and stamp < start:
            continue
        if end is not None and stamp > end:
            continue
        samples.append({"timestamp": stamp, **nav[stamp]})

    positions = [row for row in samples if "x" in row and "y" in row]
    distance = sum(
        math.hypot(b["x"] - a["x"], b["y"] - a["y"])
        for a, b in zip(positions, positions[1:])
    )
    speeds = [row["speed"] for row in samples if "speed" in row]

    final = None
    error = None
    if positions:
        final = {"x": rounded(positions[-1]["x"]), "y": rounded(positions[-1]["y"])}
        error = math.hypot(positions[-1]["x"] - home[0], positions[-1]["y"] - home[1])

    metrics = {
        "path_distance_m": rounded(distance),
        "mean_speed_mps": rounded(sum(speeds) / len(speeds)) if speeds else None,
        "max_speed_mps": rounded(max(speeds)) if speeds else None,
        "final_position": final,
        "home_position": {"x": home[0], "y": home[1]},
        "final_position_error_m": rounded(error),
        "sample_count": len(samples),
    }
    return metrics, samples


def telemetry(samples, deploy, period):
    output = []
    last = None
    for row in samples:
        stamp = row["timestamp"]
        if last is not None and stamp - last < period:
            continue
        item = {"t": round(stamp - (deploy or 0.0), 3)}
        for key in ("x", "y", "speed", "heading"):
            if key in row:
                item[key] = rounded(row[key])
        output.append(item)
        last = stamp
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--sample-period", type=float, default=1.0)
    args = parser.parse_args()

    run_dir = args.run_dir.expanduser().resolve()
    if not run_dir.is_dir() or args.sample_period <= 0:
        print("ERROR: invalid run directory or sample period", file=sys.stderr)
        return 2

    state = load_state(run_dir)
    alog = find_alog(run_dir, state)
    if alog is None:
        print("ERROR: no .alog file found", file=sys.stderr)
        return 1

    events, nav, efficiency, summary_all, return_odo, warnings = parse_alog(alog)
    deploy = event_time(events, "DEPLOY", "true")
    returned = event_time(events, "RETURN", "true", deploy)
    completed = event_time(events, "MISSION", "complete", deploy)

    summaries = [key_values(value) for _t, name, _s, value in events if name == "SUMMARY"]
    survey_duration = summaries[-1].get("time") if summaries else None
    mission_duration = completed - deploy if completed is not None and deploy is not None else None
    return_duration = completed - returned if completed is not None and returned is not None else None

    navigation, samples = navigation_metrics(
        nav, deploy, completed, home_position(run_dir)
    )
    successful = completed is not None and state.get("status") in (None, "complete")
    ignored_warnings = []
    benign_warning = "waypt_return: No waypts given. Set val to empty if intentional"
    if successful and benign_warning in warnings:
        warnings = [warning for warning in warnings if warning != benign_warning]
        ignored_warnings.append(benign_warning)
    distance_efficiency = efficiency.get("distance")
    if successful:
        cost = (
            mission_duration
            + max(0.0, 1.0 - (distance_efficiency or 1.0)) * 100.0
            + (navigation["final_position_error_m"] or 0.0) * 10.0
            + len(warnings) * 100.0
        )
    else:
        cost = 1_000_000.0 + (mission_duration or 0.0)

    result = {
        "schema_version": 1,
        "run_id": state.get("run_id", run_dir.name),
        "mission": state.get("mission"),
        "status": "complete" if successful else state.get("status", "incomplete"),
        "successful": successful,
        "time_warp": state.get("time_warp"),
        "run_directory": str(run_dir),
        "alog": str(alog),
        "timing": {
            "deploy_moos_time": rounded(deploy),
            "survey_complete_moos_time": rounded(returned),
            "mission_complete_moos_time": rounded(completed),
            "survey_duration_s": rounded(survey_duration),
            "return_duration_s": rounded(return_duration),
            "mission_duration_s": rounded(mission_duration),
        },
        "navigation": navigation,
        "waypoint": {
            "survey_distance_efficiency": rounded(distance_efficiency),
            "survey_time_efficiency": rounded(efficiency.get("time")),
            "survey_efficiency_summary": {
                key: rounded(value) for key, value in summary_all.items()
            },
            "return_odo_distance_m": rounded(return_odo),
        },
        "warnings": warnings,
        "ignored_warnings": ignored_warnings,
        "objective": {
            "name": "provisional_cost_v1",
            "direction": "minimize",
            "value": rounded(cost),
            "provisional": True,
        },
        "telemetry_file": "telemetry.json",
        "runner_error": state.get("error"),
    }
    chart_data = {
        "schema_version": 1,
        "run_id": result["run_id"],
        "sample_period_moos_s": args.sample_period,
        "samples": telemetry(samples, deploy, args.sample_period),
    }

    (run_dir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (run_dir / "telemetry.json").write_text(
        json.dumps(chart_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if successful else 1


if __name__ == "__main__":
    raise SystemExit(main())
