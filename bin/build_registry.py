#!/usr/bin/env python3

import argparse
import datetime as dt
import hashlib
import json
import math
import os
import statistics
import sys
from pathlib import Path


LAB_ROOT = Path(
    os.environ.get(
        "OPENCLAW_MOOS_LAB_ROOT",
        Path.home() / "openclaw-moos-lab",
    )
).expanduser()

RUNS_DIR = LAB_ROOT / "runs"
REGISTRY_DIR = LAB_ROOT / "registry"
POLICY_PATH = LAB_ROOT / "config" / "parameter_policy.json"


def now():
    return dt.datetime.now().astimezone().isoformat(
        timespec="seconds"
    )


def load_json(path):
    if not path.is_file():
        return {}

    try:
        value = json.loads(
            path.read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError):
        return {}

    return value if isinstance(value, dict) else {}


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")

    temporary.write_text(
        json.dumps(
            value,
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    temporary.replace(path)


def number(value):
    if isinstance(value, bool):
        return None

    if not isinstance(value, (int, float)):
        return None

    value = float(value)

    if not math.isfinite(value):
        return None

    return value


def nested_number(document, *keys):
    value = document

    for key in keys:
        if not isinstance(value, dict):
            return None

        value = value.get(key)

    return number(value)


def first_dict(*values):
    for value in values:
        if isinstance(value, dict) and value:
            return value

    return {}


def first_text(*values):
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()

    return None


def parameter_signature(parameters):
    canonical = json.dumps(
        parameters,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(
        canonical.encode("utf-8")
    ).hexdigest()[:12]


def calculate_stats(values):
    if not values:
        return None

    mean_value = statistics.fmean(values)
    deviation = (
        statistics.pstdev(values)
        if len(values) > 1
        else 0.0
    )

    return {
        "mean": round(mean_value, 8),
        "standard_deviation": round(deviation, 8),
        "minimum": round(min(values), 8),
        "maximum": round(max(values), 8),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--min-repeats",
        type=int,
        default=3,
    )
    # MISSION_REGISTRY_V1
    parser.add_argument(
        "--mission-context",
        default=None,
    )
    args = parser.parse_args()
    from mission_support import registry_directory
    global REGISTRY_DIR
    REGISTRY_DIR = registry_directory(
        LAB_ROOT,
        args.mission_context,
    )

    if args.min_repeats < 1:
        print(
            "ERROR: --min-repeats must be at least 1",
            file=sys.stderr,
        )
        return 2

    policy = load_json(POLICY_PATH)
    policy_parameters = policy.get("parameters")

    if not isinstance(policy_parameters, dict):
        print(
            f"ERROR: invalid parameter policy: {POLICY_PATH}",
            file=sys.stderr,
        )
        return 2

    defaults = {}

    for name, specification in policy_parameters.items():
        if not isinstance(specification, dict):
            continue

        default = number(specification.get("default"))

        if default is not None:
            defaults[name] = default

    records = []

    if RUNS_DIR.is_dir():
        run_directories = sorted(RUNS_DIR.iterdir())
    else:
        run_directories = []

    for run_dir in run_directories:
        if not run_dir.is_dir():
            continue

        state = load_json(run_dir / "state.json")
        if (
            state.get("mission_context")
            != args.mission_context
        ):
            continue
        result = load_json(run_dir / "result.json")
        experiment = load_json(
            run_dir / "experiment.json"
        )
        candidate = load_json(
            run_dir / "candidate.json"
        )

        if not any((state, result, experiment)):
            continue

        runner = experiment.get("runner")

        if not isinstance(runner, dict):
            runner = {}

        analysis = experiment.get("result")

        if not isinstance(analysis, dict):
            analysis = result

        raw_parameters = first_dict(
            experiment.get("parameters"),
            runner.get("parameters"),
            state.get("parameters"),
            candidate.get("parameters"),
        )

        parameters = dict(defaults)

        for name, value in raw_parameters.items():
            if name not in policy_parameters:
                continue

            numeric_value = number(value)

            if numeric_value is not None:
                parameters[name] = numeric_value

        candidate_name = first_text(
            experiment.get("candidate_name"),
            runner.get("candidate_name"),
            state.get("candidate_name"),
            candidate.get("name"),
        )

        if candidate_name is None:
            candidate_name = (
                "baseline"
                if not raw_parameters
                else "unnamed_candidate"
            )

        objective_value = nested_number(
            analysis,
            "objective",
            "value",
        )

        successful = bool(
            analysis.get("successful") is True
            and objective_value is not None
        )

        signature = parameter_signature(parameters)

        record = {
            "run_id": first_text(
                experiment.get("run_id"),
                analysis.get("run_id"),
                state.get("run_id"),
                run_dir.name,
            ),
            "started_at": first_text(
                experiment.get("started_at"),
                state.get("started_at"),
            ),
            "status": first_text(
                experiment.get("status"),
                analysis.get("status"),
                state.get("status"),
            ),
            "successful": successful,
            "candidate_name": candidate_name,
            "parameter_signature": signature,
            "parameters": parameters,
            "objective_value": objective_value,
            "mission_duration_s": nested_number(
                analysis,
                "timing",
                "mission_duration_s",
            ),
            "survey_duration_s": nested_number(
                analysis,
                "timing",
                "survey_duration_s",
            ),
            "path_distance_m": nested_number(
                analysis,
                "navigation",
                "path_distance_m",
            ),
            "final_position_error_m": nested_number(
                analysis,
                "navigation",
                "final_position_error_m",
            ),
            "survey_distance_efficiency": nested_number(
                analysis,
                "waypoint",
                "survey_distance_efficiency",
            ),
            "run_directory": str(run_dir),
        }

        records.append(record)

    groups = {}

    for record in records:
        signature = record["parameter_signature"]

        group = groups.setdefault(
            signature,
            {
                "parameter_signature": signature,
                "candidate_names": set(),
                "parameters": record["parameters"],
                "records": [],
            },
        )

        group["candidate_names"].add(
            record["candidate_name"]
        )
        group["records"].append(record)

    leaderboard = []

    metric_names = [
        "objective_value",
        "mission_duration_s",
        "survey_duration_s",
        "path_distance_m",
        "final_position_error_m",
        "survey_distance_efficiency",
    ]

    for signature, group in groups.items():
        successful_records = [
            record
            for record in group["records"]
            if record["successful"]
        ]

        objective_records = [
            record
            for record in successful_records
            if record["objective_value"] is not None
        ]

        if not objective_records:
            continue

        best_record = min(
            objective_records,
            key=lambda record: record["objective_value"],
        )

        metric_statistics = {}

        for metric_name in metric_names:
            values = [
                record[metric_name]
                for record in successful_records
                if record[metric_name] is not None
            ]

            metric_statistics[metric_name] = (
                calculate_stats(values)
            )

        successful_runs = len(successful_records)

        leaderboard.append(
            {
                "rank": None,
                "parameter_signature": signature,
                "candidate_names": sorted(
                    group["candidate_names"]
                ),
                "parameters": group["parameters"],
                "total_runs": len(group["records"]),
                "successful_runs": successful_runs,
                "failed_runs": (
                    len(group["records"])
                    - successful_runs
                ),
                "confirmed": (
                    successful_runs >= args.min_repeats
                ),
                "metrics": metric_statistics,
                "best_observed_run_id": (
                    best_record["run_id"]
                ),
                "best_observed_objective": (
                    best_record["objective_value"]
                ),
            }
        )

    leaderboard.sort(
        key=lambda item: (
            item["metrics"]["objective_value"]["mean"],
            item["parameter_signature"],
        )
    )

    for rank, item in enumerate(leaderboard, start=1):
        item["rank"] = rank

    confirmed_candidates = [
        item
        for item in leaderboard
        if item["confirmed"]
    ]

    if confirmed_candidates:
        selected = confirmed_candidates[0]
        best_status = "confirmed"
        selection_basis = "confirmed_mean_objective"
    elif leaderboard:
        selected = leaderboard[0]
        best_status = "provisional"
        selection_basis = "provisional_mean_objective"
    else:
        selected = None
        best_status = "empty"
        selection_basis = None

    generated_at = now()

    history_document = {
        "schema_version": 1,
        "generated_at": generated_at,
        "total_runs": len(records),
        "successful_runs": sum(
            1 for record in records
            if record["successful"]
        ),
        "failed_runs": sum(
            1 for record in records
            if not record["successful"]
        ),
        "runs": records,
    }

    leaderboard_document = {
        "schema_version": 1,
        "generated_at": generated_at,
        "minimum_repeats_for_confirmation": (
            args.min_repeats
        ),
        "candidate_count": len(leaderboard),
        "leaderboard": leaderboard,
    }

    if selected is None:
        best_document = {
            "schema_version": 1,
            "generated_at": generated_at,
            "status": "empty",
            "selection_basis": None,
            "candidate": None,
        }
    else:
        best_document = {
            "schema_version": 1,
            "generated_at": generated_at,
            "status": best_status,
            "selection_basis": selection_basis,
            "minimum_repeats_for_confirmation": (
                args.min_repeats
            ),
            "candidate": selected,
        }

    write_json(
        REGISTRY_DIR / "history.json",
        history_document,
    )
    write_json(
        REGISTRY_DIR / "leaderboard.json",
        leaderboard_document,
    )
    write_json(
        REGISTRY_DIR / "best.json",
        best_document,
    )

    summary = {
        "status": "updated",
        "total_runs": len(records),
        "successful_runs": (
            history_document["successful_runs"]
        ),
        "ranked_parameter_sets": len(leaderboard),
        "best_status": best_status,
        "best_candidate_names": (
            selected["candidate_names"]
            if selected
            else []
        ),
        "best_objective_mean": (
            selected["metrics"]["objective_value"]["mean"]
            if selected
            else None
        ),
        "registry_directory": str(REGISTRY_DIR),
    }

    print(
        json.dumps(
            summary,
            ensure_ascii=False,
            indent=2,
        )
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
