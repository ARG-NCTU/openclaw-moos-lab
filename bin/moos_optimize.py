#!/usr/bin/env python3


# MOOS_RUNTIME_ENV_V1
import sys as _moos_env_sys
from pathlib import Path as _MoosEnvPath
_moos_env_root = _MoosEnvPath(__file__).resolve().parents[1]
if str(_moos_env_root / 'dashboard') not in _moos_env_sys.path:
    _moos_env_sys.path.insert(0, str(_moos_env_root / 'dashboard'))
from moos_runtime_env import configure_runtime_environment as _configure_moos_env
_configure_moos_env(_moos_env_root)
# END_MOOS_RUNTIME_ENV_V1

import argparse
import datetime as dt
import fcntl
import json
import shutil
import subprocess
import sys
from pathlib import Path


LAB_ROOT = Path.home() / "openclaw-moos-lab"

EXPERIMENT = LAB_ROOT / "bin" / "moos_experiment.py"
REPEATER = LAB_ROOT / "bin" / "repeat_experiment.py"
GENERATOR = LAB_ROOT / "bin" / "generate_candidate.py"
REGISTRY_BUILDER = LAB_ROOT / "bin" / "build_registry.py"

OPTIMIZER_CONFIG = (
    LAB_ROOT / "config" / "optimizer_config.json"
)

NEXT_CANDIDATE = (
    LAB_ROOT / "config" / "candidates"
    / "next_candidate.json"
)

BEST_PATH = LAB_ROOT / "registry" / "best.json"
HISTORY_PATH = LAB_ROOT / "registry" / "history.json"
LEADERBOARD_PATH = (
    LAB_ROOT / "registry" / "leaderboard.json"
)

OPTIMIZER_DIR = LAB_ROOT / "optimizer"
SESSIONS_DIR = OPTIMIZER_DIR / "sessions"
STATE_PATH = OPTIMIZER_DIR / "state.json"
LOCK_PATH = OPTIMIZER_DIR / "optimizer.lock"
PAUSE_PATH = OPTIMIZER_DIR / "PAUSE"
STOP_PATH = OPTIMIZER_DIR / "STOP"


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


def text_value(value):
    if value is None:
        return ""

    if isinstance(value, bytes):
        return value.decode(
            "utf-8",
            errors="replace",
        )

    return str(value)


def run_command(command, timeout):
    try:
        result = subprocess.run(
            command,
            text=True,
            capture_output=True,
            timeout=timeout,
        )

        return {
            "returncode": result.returncode,
            "timed_out": False,
            "stdout": result.stdout or "",
            "stderr": result.stderr or "",
        }

    except subprocess.TimeoutExpired as exc:
        return {
            "returncode": None,
            "timed_out": True,
            "stdout": text_value(exc.stdout),
            "stderr": text_value(exc.stderr),
        }


def parse_json(text):
    stripped = text.strip()

    if not stripped:
        return None

    try:
        value = json.loads(stripped)
    except json.JSONDecodeError:
        return None

    return value if isinstance(value, dict) else None


def rebuild_registry(min_repeats):
    command = [
        sys.executable,
        str(REGISTRY_BUILDER),
        "--min-repeats",
        str(min_repeats),
    ]

    result = run_command(command, 60)
    document = parse_json(result["stdout"])

    return result, document


def get_best_info():
    document = load_json(BEST_PATH)
    candidate = document.get("candidate")

    if not isinstance(candidate, dict):
        return None

    metrics = candidate.get("metrics")

    if not isinstance(metrics, dict):
        return None

    objective = metrics.get("objective_value")

    if not isinstance(objective, dict):
        return None

    mean_value = objective.get("mean")

    if not isinstance(mean_value, (int, float)):
        return None

    return {
        "status": document.get("status"),
        "parameter_signature": candidate.get(
            "parameter_signature"
        ),
        "candidate_names": candidate.get(
            "candidate_names",
            [],
        ),
        "objective_mean": float(mean_value),
        "parameters": candidate.get(
            "parameters",
            {},
        ),
    }


def tested_signatures():
    history = load_json(HISTORY_PATH)
    runs = history.get("runs")

    signatures = set()

    if not isinstance(runs, list):
        return signatures

    for run in runs:
        if not isinstance(run, dict):
            continue

        value = run.get("parameter_signature")

        if isinstance(value, str):
            signatures.add(value)

    return signatures


def leaderboard_entry(signature):
    document = load_json(LEADERBOARD_PATH)
    entries = document.get("leaderboard")

    if not isinstance(entries, list):
        return None

    for entry in entries:
        if not isinstance(entry, dict):
            continue

        if (
            entry.get("parameter_signature")
            == signature
        ):
            return entry

    return None


def extract_experiment_summary(document):
    if not isinstance(document, dict):
        return {
            "successful": False,
            "run_id": None,
            "objective_value": None,
            "error": "invalid experiment JSON",
        }

    analysis = document.get("result")

    if not isinstance(analysis, dict):
        analysis = {}

    objective = analysis.get("objective")

    if not isinstance(objective, dict):
        objective = {}

    value = objective.get("value")

    if not isinstance(value, (int, float)):
        value = None

    return {
        "successful": (
            document.get("successful") is True
        ),
        "run_id": document.get("run_id"),
        "objective_value": value,
        "error": document.get("error"),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--max-candidates",
        type=int,
        default=1,
    )
    parser.add_argument(
        "--warp",
        type=int,
        default=10,
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=180,
    )
    args = parser.parse_args()

    if (
        args.max_candidates < 1
        or args.max_candidates > 50
        or args.warp < 1
        or args.timeout < 10
    ):
        print(
            "ERROR: invalid numeric argument",
            file=sys.stderr,
        )
        return 2

    required_files = [
        EXPERIMENT,
        REPEATER,
        GENERATOR,
        REGISTRY_BUILDER,
        OPTIMIZER_CONFIG,
    ]

    missing = [
        str(path)
        for path in required_files
        if not path.is_file()
    ]

    if missing:
        print(
            "ERROR: missing required files: "
            + ", ".join(missing),
            file=sys.stderr,
        )
        return 2

    config = load_json(OPTIMIZER_CONFIG)

    confirmation_runs = int(
        config.get(
            "confirmation_successful_runs",
            3,
        )
    )

    improvement_threshold = float(
        config.get(
            "minimum_improvement_percent",
            0.5,
        )
    )

    maximum_failures = int(
        config.get(
            "maximum_consecutive_failures",
            2,
        )
    )

    if (
        confirmation_runs < 1
        or improvement_threshold < 0
        or maximum_failures < 1
    ):
        print(
            "ERROR: invalid optimizer configuration",
            file=sys.stderr,
        )
        return 2

    OPTIMIZER_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )
    SESSIONS_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    with LOCK_PATH.open(
        "a+",
        encoding="utf-8",
    ) as lock_file:
        try:
            fcntl.flock(
                lock_file.fileno(),
                fcntl.LOCK_EX | fcntl.LOCK_NB,
            )
        except BlockingIOError:
            print(
                json.dumps(
                    {
                        "status": "error",
                        "error": (
                            "another optimizer is running"
                        ),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 2

        session_id = dt.datetime.now().strftime(
            "%Y%m%d_%H%M%S_%f"
        )

        session_dir = (
            SESSIONS_DIR / session_id
        )
        session_dir.mkdir(parents=True)

        lock_file.seek(0)
        lock_file.truncate()
        lock_file.write(
            json.dumps(
                {
                    "pid": __import__("os").getpid(),
                    "session_id": session_id,
                    "started_at": now(),
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        lock_file.flush()

        state = {
            "schema_version": 1,
            "session_id": session_id,
            "status": "running",
            "started_at": now(),
            "ended_at": None,
            "max_candidates": args.max_candidates,
            "warp": args.warp,
            "timeout": args.timeout,
            "improvement_threshold_percent": (
                improvement_threshold
            ),
            "confirmation_successful_runs": (
                confirmation_runs
            ),
            "maximum_consecutive_failures": (
                maximum_failures
            ),
            "tested_candidates": 0,
            "consecutive_failures": 0,
            "candidates": [],
            "best_before": None,
            "best_after": None,
            "error": None,
        }

        session_state_path = (
            session_dir / "session.json"
        )

        write_json(STATE_PATH, state)
        write_json(session_state_path, state)

        registry_result, registry_summary = (
            rebuild_registry(confirmation_runs)
        )

        if registry_result["returncode"] != 0:
            state["status"] = "error"
            state["error"] = (
                "unable to rebuild registry"
            )
            state["ended_at"] = now()
            write_json(STATE_PATH, state)
            write_json(session_state_path, state)

            print(
                json.dumps(
                    state,
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 1

        state["best_before"] = get_best_info()

        for candidate_index in range(
            1,
            args.max_candidates + 1,
        ):
            if STOP_PATH.exists():
                state["status"] = "stopped"
                break

            if PAUSE_PATH.exists():
                state["status"] = "paused"
                break

            incumbent = get_best_info()

            if incumbent is None:
                state["status"] = "error"
                state["error"] = (
                    "confirmed best candidate unavailable"
                )
                break

            candidate_document = load_json(
                NEXT_CANDIDATE
            )

            candidate_signature = (
                candidate_document.get(
                    "parameter_signature"
                )
            )

            if (
                not candidate_document
                or not isinstance(
                    candidate_signature,
                    str,
                )
                or candidate_signature
                in tested_signatures()
            ):
                generator_result = run_command(
                    [
                        sys.executable,
                        str(GENERATOR),
                    ],
                    30,
                )

                generator_document = parse_json(
                    generator_result["stdout"]
                )

                if generator_result["returncode"] != 0:
                    if (
                        isinstance(
                            generator_document,
                            dict,
                        )
                        and generator_document.get(
                            "status"
                        )
                        == "search_space_exhausted"
                    ):
                        state["status"] = (
                            "search_space_exhausted"
                        )
                    else:
                        state["status"] = "error"
                        state["error"] = (
                            "candidate generation failed"
                        )

                    break

                candidate_document = load_json(
                    NEXT_CANDIDATE
                )
                candidate_signature = (
                    candidate_document.get(
                        "parameter_signature"
                    )
                )

            if not isinstance(
                candidate_signature,
                str,
            ):
                state["status"] = "error"
                state["error"] = (
                    "generated candidate has no signature"
                )
                break

            session_candidate = (
                session_dir
                / f"candidate_{candidate_index:03d}.json"
            )

            shutil.copy2(
                NEXT_CANDIDATE,
                session_candidate,
            )

            candidate_record = {
                "index": candidate_index,
                "candidate_name": (
                    candidate_document.get("name")
                ),
                "candidate_signature": (
                    candidate_signature
                ),
                "candidate_file": str(
                    session_candidate
                ),
                "changed_parameter": (
                    candidate_document.get(
                        "changed_parameter"
                    )
                ),
                "direction": (
                    candidate_document.get(
                        "direction"
                    )
                ),
                "parameters": (
                    candidate_document.get(
                        "parameters"
                    )
                ),
                "incumbent_before": incumbent,
                "initial_run": None,
                "improvement_percent": None,
                "promising": False,
                "confirmation": None,
                "final_entry": None,
            }

            experiment_result = run_command(
                [
                    sys.executable,
                    str(EXPERIMENT),
                    "--warp",
                    str(args.warp),
                    "--timeout",
                    str(args.timeout),
                    "--params",
                    str(session_candidate),
                ],
                args.timeout + 120,
            )

            experiment_document = parse_json(
                experiment_result["stdout"]
            )

            initial_summary = (
                extract_experiment_summary(
                    experiment_document
                )
            )

            initial_summary["returncode"] = (
                experiment_result["returncode"]
            )
            initial_summary["timed_out"] = (
                experiment_result["timed_out"]
            )

            candidate_record["initial_run"] = (
                initial_summary
            )

            registry_result, registry_summary = (
                rebuild_registry(
                    confirmation_runs
                )
            )

            if registry_result["returncode"] != 0:
                candidate_record["registry_error"] = (
                    "registry rebuild failed"
                )
                state["candidates"].append(
                    candidate_record
                )
                state["status"] = "error"
                state["error"] = (
                    "registry rebuild failed"
                )
                break

            state["tested_candidates"] += 1

            if not initial_summary["successful"]:
                state["consecutive_failures"] += 1
                state["candidates"].append(
                    candidate_record
                )

                write_json(STATE_PATH, state)
                write_json(
                    session_state_path,
                    state,
                )

                if (
                    state["consecutive_failures"]
                    >= maximum_failures
                ):
                    state["status"] = "failed"
                    state["error"] = (
                        "maximum consecutive failures reached"
                    )
                    break

                continue

            state["consecutive_failures"] = 0

            candidate_objective = (
                initial_summary["objective_value"]
            )
            incumbent_objective = (
                incumbent["objective_mean"]
            )

            improvement = (
                (
                    incumbent_objective
                    - candidate_objective
                )
                / incumbent_objective
                * 100.0
            )

            candidate_record[
                "improvement_percent"
            ] = round(improvement, 6)

            promising = (
                improvement
                >= improvement_threshold
            )

            candidate_record["promising"] = (
                promising
            )

            if promising:
                current_entry = leaderboard_entry(
                    candidate_signature
                )

                current_successes = (
                    current_entry.get(
                        "successful_runs",
                        0,
                    )
                    if current_entry
                    else 1
                )

                additional_runs = max(
                    0,
                    confirmation_runs
                    - current_successes,
                )

                if additional_runs > 0:
                    repeat_result = run_command(
                        [
                            sys.executable,
                            str(REPEATER),
                            "--params",
                            str(session_candidate),
                            "--repeats",
                            str(additional_runs),
                            "--max-failures",
                            str(maximum_failures),
                            "--warp",
                            str(args.warp),
                            "--timeout",
                            str(args.timeout),
                            "--min-repeats",
                            str(confirmation_runs),
                        ],
                        (
                            additional_runs
                            * (args.timeout + 120)
                            + 120
                        ),
                    )

                    repeat_document = parse_json(
                        repeat_result["stdout"]
                    )

                    candidate_record[
                        "confirmation"
                    ] = {
                        "requested_additional_runs": (
                            additional_runs
                        ),
                        "returncode": (
                            repeat_result["returncode"]
                        ),
                        "timed_out": (
                            repeat_result["timed_out"]
                        ),
                        "status": (
                            repeat_document.get(
                                "status"
                            )
                            if repeat_document
                            else "invalid_result"
                        ),
                        "successful_runs": (
                            repeat_document.get(
                                "successful_runs"
                            )
                            if repeat_document
                            else None
                        ),
                        "failed_runs": (
                            repeat_document.get(
                                "failed_runs"
                            )
                            if repeat_document
                            else None
                        ),
                    }

                    if repeat_result["returncode"] != 0:
                        state[
                            "consecutive_failures"
                        ] += 1
                else:
                    candidate_record[
                        "confirmation"
                    ] = {
                        "requested_additional_runs": 0,
                        "status": "already_confirmed",
                    }

                rebuild_registry(
                    confirmation_runs
                )

            candidate_record["final_entry"] = (
                leaderboard_entry(
                    candidate_signature
                )
            )

            state["candidates"].append(
                candidate_record
            )

            write_json(STATE_PATH, state)
            write_json(
                session_state_path,
                state,
            )

            if (
                state["consecutive_failures"]
                >= maximum_failures
            ):
                state["status"] = "failed"
                state["error"] = (
                    "maximum consecutive failures reached"
                )
                break

        if state["status"] == "running":
            state["status"] = "complete"

        state["best_after"] = get_best_info()
        state["ended_at"] = now()

        write_json(STATE_PATH, state)
        write_json(session_state_path, state)

        print(
            json.dumps(
                state,
                ensure_ascii=False,
                indent=2,
            )
        )

        if state["status"] in {
            "complete",
            "paused",
            "stopped",
            "search_space_exhausted",
        }:
            return 0

        return 1


if __name__ == "__main__":
    raise SystemExit(main())
