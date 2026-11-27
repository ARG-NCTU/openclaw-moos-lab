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
REGISTRY_BUILDER = LAB_ROOT / "bin" / "build_registry.py"
BATCHES_DIR = LAB_ROOT / "batches"
BATCH_LOCK = LAB_ROOT / "batch.lock"
LATEST_BATCH = LAB_ROOT / "latest_batch.json"


def now():
    return dt.datetime.now().astimezone().isoformat(
        timespec="seconds"
    )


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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--params",
        type=Path,
        required=True,
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=3,
        help="Number of new successful runs required",
    )
    parser.add_argument(
        "--max-failures",
        type=int,
        default=2,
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
    parser.add_argument(
        "--min-repeats",
        type=int,
        default=3,
    )

    args = parser.parse_args()

    params_path = args.params.expanduser().resolve()

    if not params_path.is_file():
        print(
            f"ERROR: parameter file not found: {params_path}",
            file=sys.stderr,
        )
        return 2

    if not EXPERIMENT.is_file():
        print(
            f"ERROR: experiment controller missing: {EXPERIMENT}",
            file=sys.stderr,
        )
        return 2

    if not REGISTRY_BUILDER.is_file():
        print(
            f"ERROR: registry builder missing: {REGISTRY_BUILDER}",
            file=sys.stderr,
        )
        return 2

    if (
        args.repeats < 1
        or args.max_failures < 1
        or args.warp < 1
        or args.timeout < 10
        or args.min_repeats < 1
    ):
        print(
            "ERROR: invalid numeric argument",
            file=sys.stderr,
        )
        return 2

    BATCHES_DIR.mkdir(parents=True, exist_ok=True)

    with BATCH_LOCK.open("a+", encoding="utf-8") as lock_file:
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
                            "another repeat batch is already running"
                        ),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 2

        batch_id = dt.datetime.now().strftime(
            "%Y%m%d_%H%M%S_%f"
        )

        batch_dir = BATCHES_DIR / batch_id
        batch_dir.mkdir(parents=True)

        batch_candidate = batch_dir / "candidate.json"
        shutil.copy2(params_path, batch_candidate)

        lock_file.seek(0)
        lock_file.truncate()
        lock_file.write(
            json.dumps(
                {
                    "batch_id": batch_id,
                    "started_at": now(),
                    "params": str(params_path),
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        lock_file.flush()

        batch = {
            "schema_version": 1,
            "batch_id": batch_id,
            "status": "running",
            "started_at": now(),
            "ended_at": None,
            "candidate_file": str(batch_candidate),
            "requested_successful_runs": args.repeats,
            "maximum_failures": args.max_failures,
            "warp": args.warp,
            "timeout": args.timeout,
            "attempts": 0,
            "successful_runs": 0,
            "failed_runs": 0,
            "runs": [],
            "registry_update": None,
            "error": None,
        }

        batch_path = batch_dir / "batch.json"
        write_json(batch_path, batch)
        write_json(LATEST_BATCH, batch)

        while (
            batch["successful_runs"] < args.repeats
            and batch["failed_runs"] < args.max_failures
        ):
            attempt_number = batch["attempts"] + 1

            command = [
                sys.executable,
                str(EXPERIMENT),
                "--warp",
                str(args.warp),
                "--timeout",
                str(args.timeout),
                "--params",
                str(batch_candidate),
            ]

            command_data = run_command(
                command,
                args.timeout + 120,
            )

            document = parse_json(
                command_data["stdout"]
            )

            if document is None:
                successful = False
                run_id = None
                candidate_name = None
                objective_value = None
                error = "experiment did not return valid JSON"
            else:
                successful = (
                    document.get("successful") is True
                    and command_data["returncode"] == 0
                )

                run_id = document.get("run_id")
                candidate_name = document.get(
                    "candidate_name"
                )

                analysis = document.get("result")

                if not isinstance(analysis, dict):
                    analysis = {}

                objective = analysis.get("objective")

                if not isinstance(objective, dict):
                    objective = {}

                objective_value = objective.get("value")
                error = document.get("error")

            run_record = {
                "attempt": attempt_number,
                "successful": successful,
                "run_id": run_id,
                "candidate_name": candidate_name,
                "objective_value": objective_value,
                "returncode": command_data["returncode"],
                "timed_out": command_data["timed_out"],
                "error": error,
            }

            if document is None:
                run_record["stdout_tail"] = (
                    command_data["stdout"][-2000:]
                )
                run_record["stderr_tail"] = (
                    command_data["stderr"][-2000:]
                )

            batch["attempts"] += 1
            batch["runs"].append(run_record)

            if successful:
                batch["successful_runs"] += 1
            else:
                batch["failed_runs"] += 1

            write_json(batch_path, batch)
            write_json(LATEST_BATCH, batch)

        registry_command = [
            sys.executable,
            str(REGISTRY_BUILDER),
            "--min-repeats",
            str(args.min_repeats),
        ]

        # MISSION_REPEAT_V1
        mission_context = json.loads(
            batch_candidate.read_text(
                encoding="utf-8"
            )
        ).get("mission_context")

        if mission_context:
            registry_command.extend([
                "--mission-context",
                mission_context,
            ])

        registry_data = run_command(
            registry_command,
            60,
        )

        registry_summary = parse_json(
            registry_data["stdout"]
        )

        registry_log = (
            "STDOUT:\n"
            + registry_data["stdout"]
            + "\nSTDERR:\n"
            + registry_data["stderr"]
        )

        (batch_dir / "registry_command.log").write_text(
            registry_log,
            encoding="utf-8",
        )

        batch["registry_update"] = {
            "returncode": registry_data["returncode"],
            "timed_out": registry_data["timed_out"],
            "summary": registry_summary,
        }

        if batch["successful_runs"] >= args.repeats:
            batch["status"] = "complete"
        else:
            batch["status"] = "failed"
            batch["error"] = (
                "maximum failure count reached before "
                "requested successful runs"
            )

        batch["ended_at"] = now()

        write_json(batch_path, batch)
        write_json(LATEST_BATCH, batch)

        print(
            json.dumps(
                batch,
                ensure_ascii=False,
                indent=2,
            )
        )

        return 0 if batch["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
