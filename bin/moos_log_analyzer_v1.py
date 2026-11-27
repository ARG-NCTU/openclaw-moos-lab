#!/usr/bin/env python3
"""Offline MOOS navigation analysis; never launches MOOS processes."""

import argparse
import bisect
import csv
import datetime as dt
import json
import math
import re
import sys
from pathlib import Path


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (ValueError, TypeError):
        return None


def read_settings(alog):
    settings = {}

    for candidate in (
        alog.with_suffix("._moos"),
        alog.with_suffix(".moos"),
    ):
        if not candidate.is_file():
            continue

        with candidate.open(
            encoding="utf-8",
            errors="replace",
        ) as stream:
            for line in stream:
                if re.match(
                    r"\s*ProcessConfig\s*=",
                    line,
                    re.I,
                ):
                    break

                match = re.match(
                    r"\s*(Community|LatOrigin|LongOrigin|MOOSTimeWarp)"
                    r"\s*=\s*(.*?)\s*$",
                    line,
                    re.I,
                )

                if match:
                    settings[match[1].lower()] = (
                        match[2].split("//", 1)[0].strip()
                    )

        settings["file"] = str(candidate)
        break

    return settings


def bounding_box(points):
    if not points:
        return None

    xs = [point[1] for point in points]
    ys = [point[2] for point in points]

    return {
        "xmin_m": min(xs),
        "xmax_m": max(xs),
        "ymin_m": min(ys),
        "ymax_m": max(ys),
        "rectangle_area_m2": (
            (max(xs) - min(xs))
            * (max(ys) - min(ys))
        ),
    }


# XY_PAIRING_V1_1
def pair_xy(x_values, y_values, tolerance):
    common = set(x_values) & set(y_values)
    rows = [
        (t, x_values[t], y_values[t], t, t)
        for t in sorted(common)
    ]
    xs = sorted(set(x_values) - common)
    ys = sorted(set(y_values) - common)
    ambiguous = 0
    if tolerance > 0:
        for tx in xs:
            lo = bisect.bisect_left(ys, tx - tolerance)
            hi = bisect.bisect_right(ys, tx + tolerance)
            if hi == lo:
                continue
            if hi - lo != 1:
                ambiguous += 1
                continue
            ty = ys[lo]
            xlo = bisect.bisect_left(xs, ty - tolerance)
            xhi = bisect.bisect_right(xs, ty + tolerance)
            if xhi - xlo != 1:
                ambiguous += 1
                continue
            rows.append(
                ((tx + ty) / 2, x_values[tx], y_values[ty], tx, ty)
            )
    rows.sort()
    deltas = [abs(row[3] - row[4]) for row in rows]
    return rows, {
        "tolerance_s": tolerance,
        "exact_pairs": len(common),
        "tolerance_pairs": len(rows) - len(common),
        "ambiguous_x_samples": ambiguous,
        "unpaired_x_valid_samples": len(x_values) - len(rows),
        "unpaired_y_valid_samples": len(y_values) - len(rows),
        "max_pair_delta_s": max(deltas) if deltas else None,
        "mean_pair_delta_s": sum(deltas) / len(deltas) if deltas else None,
        "paired_time": "midpoint of original X/Y times",
        "method": "Exact first; mutually unique unmatched samples within tolerance; no reuse or coordinate interpolation.",
    }


def scan_stream(stream, args, evidence):
    first = last = epoch = None
    previous_t = None

    out_of_order = invalid = conflicts = records = 0

    xy = {"NAV_X": {}, "NAV_Y": {}}
    flag_values = {}
    speed_stats = {}
    warp_values = set()
    db_times = []

    evidence_count = 0
    warnings = []

    for line in stream:
        if line.startswith("%"):
            match = re.search(
                r"\bLOGSTART\s+([0-9.eE+-]+)",
                line,
            )

            if match:
                value = number(match[1])

                if epoch is not None and value != epoch:
                    raise ValueError(
                        "Multiple LOGSTART values; "
                        "analyze separate logs."
                    )

                epoch = value

            continue

        parts = line.split(None, 3)

        if len(parts) != 4:
            continue

        timestamp = number(parts[0])

        if timestamp is None:
            continue

        if not re.fullmatch(
            r"[A-Za-z][A-Za-z0-9_]*",
            parts[1],
        ):
            continue

        variable = parts[1]
        source = parts[2]
        value = parts[3].strip()

        records += 1

        first = (
            timestamp
            if first is None
            else min(first, timestamp)
        )
        last = (
            timestamp
            if last is None
            else max(last, timestamp)
        )

        if previous_t is not None and timestamp < previous_t:
            out_of_order += 1

        previous_t = timestamp

        if variable in xy:
            numeric = number(value)

            if numeric is None:
                invalid += 1
                continue

            key = (source, timestamp)
            target = xy[variable]

            if key in target and target[key] != numeric:
                target[key] = None
                conflicts += 1

            elif key not in target:
                target[key] = numeric

        elif variable == args.active_var:
            flag_values.setdefault(
                timestamp,
                set(),
            ).add(value.casefold())

        elif variable == "NAV_SPEED":
            numeric = number(value)

            if numeric is not None:
                stat = speed_stats.setdefault(
                    source,
                    [0, 0.0, numeric, numeric],
                )

                stat[0] += 1
                stat[1] += numeric
                stat[2] = min(stat[2], numeric)
                stat[3] = max(stat[3], numeric)

        elif variable == "PROC_WATCH_TIME_WARP":
            numeric = number(value)

            if numeric is not None:
                warp_values.add(numeric)

        elif variable == "DB_TIME":
            numeric = number(value)

            if numeric is not None:
                db_times.append((timestamp, numeric))

        if (
            variable.startswith(
                (
                    "COLREGS_AVOID_",
                    "COL22_AVOID_",
                    "AVDCOL_RANGE_",
                )
            )
            or variable in (
                "IVPHELM_BHV_ACTIVE",
                "IVPHELM_BHV_RUNNING",
            )
        ):
            evidence.writerow(
                [timestamp, variable, source, value]
            )
            evidence_count += 1

    if records == 0:
        raise ValueError("No valid alog records found.")

    sources = (
        {key[0] for key in xy["NAV_X"]}
        & {key[0] for key in xy["NAV_Y"]}
    )

    nav_source = args.nav_source

    if nav_source is None and len(sources) == 1:
        nav_source = next(iter(sources))

    if nav_source is None:
        warnings.append(
            "NAV source absent or ambiguous; "
            "trajectory metrics are NR."
        )

    x_values = {
        t: value
        for (source, t), value in xy["NAV_X"].items()
        if source == nav_source and value is not None
    }
    y_values = {
        t: value
        for (source, t), value in xy["NAV_Y"].items()
        if source == nav_source and value is not None
    }
    pairing_rows, pairing_quality = pair_xy(
        x_values, y_values, args.xy_tolerance_seconds
    )
    points = [
        (t, x, y)
        for t, x, y, _, _ in pairing_rows
    ]

    x_count = sum(
        key[0] == nav_source
        for key in xy["NAV_X"]
    )
    y_count = sum(
        key[0] == nav_source
        for key in xy["NAV_Y"]
    )

    if len(points) < max(x_count, y_count):
        warnings.append(
            "Some NAV_X/Y remain unmatched or "
            "ambiguous within tolerance; not interpolated."
        )

    if len(points) < 2:
        warnings.append(
            "Fewer than two paired points; "
            "distance is NR."
        )

    flags_ok = (
        bool(flag_values)
        and all(
            len(values) == 1
            for values in flag_values.values()
        )
    )

    if not flag_values:
        warnings.append(
            "Activity flag is missing; "
            "deployment metrics are NR."
        )

    elif not flags_ok:
        warnings.append(
            "Conflicting activity flags at the same time; "
            "deployment metrics are NR."
        )

    flags = (
        sorted(
            (t, next(iter(values)))
            for t, values in flag_values.items()
        )
        if flags_ok
        else []
    )

    flag_times = [row[0] for row in flags]
    active_value = args.active_value.casefold()

    def is_active(timestamp):
        index = (
            bisect.bisect_right(
                flag_times,
                timestamp,
            )
            - 1
        )

        if index < 0:
            return None

        return flags[index][1] == active_value

    intervals = []
    start = None

    for timestamp, value in flags:
        if value == active_value and start is None:
            start = timestamp

        elif value != active_value and start is not None:
            intervals.append(
                (start, timestamp, False)
            )
            start = None

    if start is not None:
        intervals.append((start, last, True))
        warnings.append(
            "Activity still active at EOF; "
            "last interval is right-censored."
        )

    raw_distance = 0.0
    valid_distance = 0.0
    valid_seconds = 0.0
    active_distance = 0.0
    active_seconds = 0.0
    gap_count = 0

    for previous, current in zip(
        points,
        points[1:],
    ):
        elapsed = current[0] - previous[0]

        distance = math.hypot(
            current[1] - previous[1],
            current[2] - previous[2],
        )

        raw_distance += distance

        if (
            elapsed <= 0
            or elapsed > args.max_gap_seconds
        ):
            gap_count += 1
            continue

        valid_distance += distance
        valid_seconds += elapsed

        overlap = sum(
            max(
                0.0,
                min(current[0], end)
                - max(previous[0], begin),
            )
            for begin, end, _ in intervals
        )

        active_seconds += overlap
        active_distance += (
            distance * overlap / elapsed
        )

    residuals = (
        [
            value - (epoch + timestamp)
            for timestamp, value in db_times
        ]
        if epoch is not None
        else []
    )

    active_points = [
        point
        for point in points
        if is_active(point[0]) is True
    ]

    duration = (
        sum(
            end - begin
            for begin, end, _ in intervals
        )
        if flags_ok
        else None
    )

    metrics = {
        "logstart_epoch": epoch,
        "first_record_rel_s": first,
        "last_record_rel_s": last,
        "recorded_duration_moos_s": last - first,
        "timewarp_values_in_log": sorted(warp_values),
        "db_time_samples": len(residuals),
        "db_time_max_abs_residual_s": (
            max(map(abs, residuals))
            if residuals
            else None
        ),
        "nav_source": nav_source,
        "nav_sources_available": sorted(sources),
        "paired_points": len(points),
        "xy_pairing": pairing_quality,
        "nav_x_unique_samples": x_count,
        "nav_y_unique_samples": y_count,
        "raw_sampled_polyline_m": (
            raw_distance
            if len(points) >= 2
            else None
        ),
        "gap_limited_polyline_m": (
            valid_distance
            if len(points) >= 2
            else None
        ),
        "gap_limited_observed_duration_s": (
            valid_seconds
            if len(points) >= 2
            else None
        ),
        "excluded_gap_segments": gap_count,
        "track_bbox": bounding_box(points),
        "activity_bbox": (
            bounding_box(active_points)
            if flags_ok
            else None
        ),
        "activity_observed_duration_moos_s": duration,
        "activity_gap_limited_polyline_m": (
            active_distance
            if flags_ok and len(points) >= 2
            else None
        ),
        "activity_track_observed_duration_s": (
            active_seconds
            if flags_ok and len(points) >= 2
            else None
        ),
        "activity_intervals": [
            {
                "start_rel_s": begin,
                "end_observed_rel_s": end,
                "right_censored": censored,
            }
            for begin, end, censored in intervals
        ],
        "speed_samples_by_source": {
            source: {
                "samples": stat[0],
                "sample_mean_mps": stat[1] / stat[0],
                "min_mps": stat[2],
                "max_mps": stat[3],
            }
            for source, stat in speed_stats.items()
        },
        "encounter_count": None,
        "avoidance_count": None,
        "avoidance_evidence_rows": evidence_count,
        "quality": {
            "records": records,
            "out_of_order_records": out_of_order,
            "invalid_nav_values": invalid,
            "conflicting_nav_values": conflicts,
            "warnings": warnings,
        },
    }

    tracks = (
        (
            t,
            "" if epoch is None else epoch + t,
            x, y, is_active(t),
            tx, ty, abs(tx - ty),
        )
        for t, x, y, tx, ty in pairing_rows
    )

    return metrics, tracks


def main():
    parser = argparse.ArgumentParser(
        description="Offline navigation analysis v1"
    )

    parser.add_argument(
        "--input",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--active-var",
        default="DEPLOY",
    )
    parser.add_argument(
        "--active-value",
        default="true",
    )
    parser.add_argument("--nav-source")
    parser.add_argument(
        "--max-gap-seconds",
        type=float,
        default=2.0,
    )

    parser.add_argument(
        "--xy-tolerance-seconds",
        type=float,
        default=0.0,
    )
    args = parser.parse_args()
    if (
        not math.isfinite(args.xy_tolerance_seconds)
        or args.xy_tolerance_seconds < 0
    ):
        parser.error("--xy-tolerance-seconds must be finite and nonnegative.")

    if (
        not math.isfinite(args.max_gap_seconds)
        or args.max_gap_seconds <= 0
    ):
        parser.error(
            "--max-gap-seconds must be "
            "finite and positive."
        )

    source = args.input.expanduser().resolve()
    output = args.output.expanduser().resolve()

    if source.is_file() and source.suffix == ".alog":
        paths = [source]
    elif source.is_dir():
        paths = sorted(source.rglob("*.alog"))
    else:
        paths = []

    if not paths:
        parser.error(
            "Input must contain at least one .alog."
        )

    if output.exists():
        parser.error(
            "Output exists; use a NEW directory "
            "to preserve earlier results."
        )

    if source.is_dir() and (
        output == source
        or source in output.parents
    ):
        parser.error(
            "Output must be outside the "
            "raw input directory."
        )

    if any(
        output == path
        or output in path.parents
        for path in paths
    ):
        parser.error(
            "Output cannot be a source path "
            "or its ancestor."
        )

    output.mkdir(parents=True)

    summary = {
        "schema_version": 1,
        "analyzer": "navigation_v1",
        "status": "running",
        "created_at": dt.datetime.now(
            dt.timezone.utc
        ).isoformat(),
        "settings": {
            "active_var": args.active_var,
            "active_value": args.active_value,
            "max_gap_seconds": args.max_gap_seconds,
            "nav_source": args.nav_source,
        },
        "definitions": {
            "units": (
                "Standard MOOS local XY: m; "
                "NAV_SPEED: m/s; time: MOOS seconds."
            ),
            "NR": (
                "JSON null means unavailable or "
                "not yet validated, NOT zero."
            ),
            "distance": (
                "Sampled GPS polyline; includes jitter. "
                "Gap-limited version does not bridge "
                "gaps longer than max_gap_seconds."
            ),
            "area": (
                "Axis-aligned trajectory bounding "
                "rectangle, NOT actual surveyed coverage."
            ),
            "activity": (
                "Observed active-var intervals; not "
                "necessarily productive operation."
            ),
            "boundary_distance": (
                "Linear interpolation of a valid segment "
                "crossing an activity boundary."
            ),
            "pairing": (
                "NAV_X/Y paired only at identical "
                "timestamp and source."
            ),
            "time": (
                "Absolute MOOS time=LOGSTART+relative "
                "time; warp and clock consistency must "
                "be checked before multi-vehicle matching."
            ),
            "counts": (
                "Encounter and avoidance counts remain "
                "NR in v1; evidence is retained "
                "without deduplication."
            ),
        },
        "logs": [],
    }

    summary["settings"]["xy_tolerance_seconds"] = args.xy_tolerance_seconds
    summary["definitions"]["pairing"] = (
        "Exact first, then mutually unique unmatched NAV_X/Y within "
        "xy_tolerance_seconds and same source; no sample reuse. "
        "Paired time is the midpoint; original times are retained in tracks.csv."
    )

    for index, path in enumerate(paths, 1):
        print(
            f"[{index}/{len(paths)}] {path.name}",
            flush=True,
        )

        folder = output / f"log_{index:03d}"
        folder.mkdir()

        with path.open(
            encoding="utf-8",
            errors="replace",
        ) as stream, (
            folder / "avoidance_evidence.csv"
        ).open(
            "w",
            newline="",
            encoding="utf-8",
        ) as evidence_file:

            evidence = csv.writer(evidence_file)
            evidence.writerow(
                [
                    "time_rel_s",
                    "variable",
                    "source",
                    "value",
                ]
            )

            metrics, tracks = scan_stream(
                stream,
                args,
                evidence,
            )

        metrics["source_alog"] = str(path)
        metrics["moos_settings"] = read_settings(path)
        metrics["output_folder"] = str(folder)

        with (folder / "tracks.csv").open(
            "w",
            newline="",
            encoding="utf-8",
        ) as track_file:

            writer = csv.writer(track_file)
            writer.writerow(
                [
                    "time_rel_s",
                    "absolute_moos_time",
                    "x_m",
                    "y_m",
                    "activity_flag",
                    "time_x_rel_s",
                    "time_y_rel_s",
                    "xy_pair_delta_s",
                ]
            )
            writer.writerows(tracks)

        (folder / "metrics.json").write_text(
            json.dumps(
                metrics,
                ensure_ascii=False,
                indent=2,
                allow_nan=False,
            )
            + "\n",
            encoding="utf-8",
        )

        summary["logs"].append(metrics)

    summary["status"] = "complete"

    (output / "summary.json").write_text(
        json.dumps(
            summary,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
        + "\n",
        encoding="utf-8",
    )

    print(
        json.dumps(
            {
                "ok": True,
                "logs": len(paths),
                "summary": str(
                    output / "summary.json"
                ),
            },
            ensure_ascii=False,
        )
    )

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())

    except KeyboardInterrupt:
        print(
            "Analysis interrupted; "
            "raw logs are unchanged.",
            file=sys.stderr,
        )
        raise SystemExit(130)

    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
