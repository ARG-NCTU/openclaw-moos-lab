#!/usr/bin/env python3
"""Read derived tracks and report quality candidates; never remove points."""

import argparse
import csv
import heapq
import json
import math
import sys
from pathlib import Path


def numeric(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def percentile(values, fraction):
    if not values:
        return None

    index = (len(values) - 1) * fraction
    lo = int(index)
    hi = min(lo + 1, len(values) - 1)

    return (
        values[lo]
        + (values[hi] - values[lo]) * (index - lo)
    )


def audit_rows(
    rows,
    speed_limit,
    max_gap,
    record_duration,
    min_coverage,
):
    previous = None
    first_t = last_t = None

    total = valid = invalid = nonpositive = 0
    gaps = high_speed = nonfinite_segments = 0

    maximum_gap = covered = distance = 0.0
    speeds = []
    top = []
    longest_gap = None

    for line_number, row in enumerate(rows, 2):
        total += 1

        t = numeric(row.get("time_rel_s"))
        x = numeric(row.get("x_m"))
        y = numeric(row.get("y_m"))
        absolute = numeric(
            row.get("absolute_moos_time")
        )

        if t is None or x is None or y is None:
            invalid += 1
            continue

        valid += 1
        first_t = t if first_t is None else min(first_t, t)
        last_t = t if last_t is None else max(last_t, t)

        current = (t, x, y, absolute, line_number)

        if previous is None:
            previous = current
            continue

        delta = t - previous[0]

        if delta <= 0:
            nonpositive += 1
            continue

        if delta > maximum_gap:
            maximum_gap = delta
            longest_gap = {
                "from_rel_s": previous[0],
                "to_rel_s": t,
                "gap_s": delta,
            }

        if delta > max_gap:
            gaps += 1
            previous = current
            continue

        step = math.hypot(
            x - previous[1],
            y - previous[2],
        )
        rate = step / delta

        if (
            not math.isfinite(step)
            or not math.isfinite(rate)
        ):
            nonfinite_segments += 1
            previous = current
            continue

        covered += delta
        distance += step
        speeds.append(rate)

        high_speed += rate > speed_limit

        if len(top) < 5 or rate > top[0][0]:
            event = {
                "csv_row_to": line_number,
                "from_rel_s": previous[0],
                "to_rel_s": t,
                "from_absolute_moos_time": previous[3],
                "to_absolute_moos_time": absolute,
                "dt_s": delta,
                "distance_m": step,
                "implied_speed_mps": rate,
                "from_xy_m": [
                    previous[1],
                    previous[2],
                ],
                "to_xy_m": [x, y],
            }

            item = (rate, line_number, event)

            if len(top) < 5:
                heapq.heappush(top, item)
            else:
                heapq.heapreplace(top, item)

        previous = current

    speeds.sort()

    fraction = (
        covered / record_duration
        if record_duration and record_duration > 0
        else None
    )

    issues = []

    if invalid:
        issues.append("invalid_coordinate_or_time_rows")

    if nonpositive:
        issues.append("nonincreasing_track_time")

    if nonfinite_segments:
        issues.append("nonfinite_segment_distance_or_speed")

    if not speeds:
        issues.append("insufficient_navigation_segments")

    if high_speed:
        issues.append(
            "position_speed_above_screening_reference"
        )

    if gaps:
        issues.append("navigation_gaps")

    if fraction is not None and fraction < min_coverage:
        issues.append(
            "navigation_coverage_below_screening_reference"
        )

    return {
        "screening_status": (
            "review_required"
            if issues
            else "screening_passed"
        ),
        "issues": issues,
        "track_rows": total,
        "valid_rows": valid,
        "invalid_rows": invalid,
        "nonpositive_time_segments": nonpositive,
        "first_nav_rel_s": first_t,
        "last_nav_rel_s": last_t,
        "nav_span_s": (
            last_t - first_t
            if first_t is not None
            else None
        ),
        "record_duration_moos_s": record_duration,
        "gap_limited_observed_duration_s": covered,
        "navigation_coverage_fraction_of_record": fraction,
        "gap_limited_polyline_m": (
            distance if speeds else None
        ),
        "long_gap_segments": gaps,
        "maximum_nav_gap_s": maximum_gap,
        "longest_nav_gap": longest_gap,
        "screened_segments": len(speeds),
        "segments_above_speed_reference": high_speed,
        "position_implied_speed_mps": {
            "median": percentile(speeds, 0.5),
            "p95": percentile(speeds, 0.95),
            "p99": percentile(speeds, 0.99),
            "maximum": (
                max(speeds) if speeds else None
            ),
        },
        "largest_five_short_gap_steps": [
            item[2]
            for item in sorted(top, reverse=True)
        ],
    }


def main():
    parser = argparse.ArgumentParser(
        description="Offline track quality audit v1"
    )

    parser.add_argument(
        "--batch-summary",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--screen-speed-mps",
        type=float,
        default=10.0,
    )
    parser.add_argument(
        "--max-gap-seconds",
        type=float,
        default=2.0,
    )
    parser.add_argument(
        "--min-navigation-coverage",
        type=float,
        default=0.9,
    )

    args = parser.parse_args()

    for value in (
        args.screen_speed_mps,
        args.max_gap_seconds,
    ):
        if not math.isfinite(value) or value <= 0:
            parser.error(
                "Speed and gap screening references "
                "must be positive and finite."
            )

    if (
        not math.isfinite(args.min_navigation_coverage)
        or not 0 <= args.min_navigation_coverage <= 1
    ):
        parser.error(
            "Coverage screening reference "
            "must be between 0 and 1."
        )

    source = args.batch_summary.expanduser().resolve()
    root = source.parent
    output = args.output.expanduser().resolve()

    if output.parent != root or output.suffix != ".json":
        parser.error(
            "Output must be a NEW .json file "
            "in the batch directory."
        )

    if output.exists():
        parser.error(
            "Output exists; select a new filename."
        )

    batch = json.loads(
        source.read_text(encoding="utf-8")
    )

    report = {
        "schema_version": 1,
        "source_batch_summary": str(source),
        "settings": {
            "screen_speed_mps": args.screen_speed_mps,
            "max_gap_seconds": args.max_gap_seconds,
            "min_navigation_coverage": (
                args.min_navigation_coverage
            ),
        },
        "definitions": {
            "scope": (
                "Quality screening candidates only; "
                "no points are deleted or modified."
            ),
            "speed": (
                "Distance between consecutive paired "
                "positions / MOOS time difference; "
                "assumes standard MOOS metres."
            ),
            "thresholds": (
                "Analysis references, NOT certified "
                "vessel limits or confirmed "
                "GPS-error criteria."
            ),
            "coverage": (
                "Sum of positive NAV segment durations "
                "<= max_gap / full record duration."
            ),
            "passed": (
                "Passed these checks; does NOT prove "
                "GPS accuracy or clock synchronization."
            ),
        },
        "logs": [],
    }

    for log in batch["logs"]:
        folder = Path(
            log["output_folder"]
        ).resolve()

        if root not in folder.parents:
            raise ValueError(
                "Log output folder is outside "
                "the batch directory."
            )

        metrics = json.loads(
            (folder / "metrics.json").read_text(
                encoding="utf-8"
            )
        )

        with (folder / "tracks.csv").open(
            newline="",
            encoding="utf-8-sig",
        ) as stream:
            result = audit_rows(
                csv.DictReader(stream),
                args.screen_speed_mps,
                args.max_gap_seconds,
                numeric(
                    metrics.get(
                        "recorded_duration_moos_s"
                    )
                ),
                args.min_navigation_coverage,
            )

        result.update({
            "recording_group": log["recording_group"],
            "community": log["community"],
            "source_alog": log["source_alog"],
            "output_folder": str(folder),
            "reported_nav_speed_by_source": metrics.get(
                "speed_samples_by_source"
            ),
            "activity_flag_observed_duration_moos_s": (
                metrics.get(
                    "activity_observed_duration_moos_s"
                )
            ),
        })

        report["logs"].append(result)

    report["log_count"] = len(report["logs"])

    report["review_required_logs"] = sum(
        row["screening_status"] == "review_required"
        for row in report["logs"]
    )

    with output.open(
        "x",
        encoding="utf-8",
    ) as stream:
        json.dump(
            report,
            stream,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
        stream.write("\n")

    print(
        json.dumps(
            {
                "ok": True,
                "log_count": report["log_count"],
                "review_required_logs": (
                    report["review_required_logs"]
                ),
                "quality_report": str(output),
            },
            ensure_ascii=False,
            indent=2,
        )
    )

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
    ) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
