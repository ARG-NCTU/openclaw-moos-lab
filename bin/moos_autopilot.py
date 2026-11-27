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
import subprocess
import sys
import time
from pathlib import Path


ROOT = Path.home() / "openclaw-moos-lab"
MOOS_LAB = ROOT / "bin" / "moos-lab"

AUTO_DIR = ROOT / "optimizer" / "autopilot"
STATE = AUTO_DIR / "state.json"
SERVICE = AUTO_DIR / "service.json"
LOG = AUTO_DIR / "service.log"
LOCK = AUTO_DIR / "autopilot.lock"
PAUSE = AUTO_DIR / "PAUSE"
STOP = AUTO_DIR / "STOP"


def now():
    return dt.datetime.now().astimezone().isoformat(
        timespec="seconds"
    )


def read_json(path):
    try:
        value = json.loads(
            path.read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError):
        return {}

    return value if isinstance(value, dict) else {}


def write_json(path, value):
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary = path.with_name(
        path.name + ".tmp"
    )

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


def output(value):
    print(
        json.dumps(
            value,
            ensure_ascii=False,
            indent=2,
        )
    )


def is_worker(pid):
    if not isinstance(pid, int) or pid < 1:
        return False

    try:
        command = Path(
            f"/proc/{pid}/cmdline"
        ).read_bytes()
    except OSError:
        return False

    text = command.replace(
        b"\0",
        b" ",
    ).decode(
        "utf-8",
        errors="replace",
    )

    return "moos_autopilot.py worker" in text


def run_json(command, timeout=30):
    try:
        result = subprocess.run(
            command,
            cwd=ROOT,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            "command timed out"
        )

    try:
        document = json.loads(
            result.stdout
        )
    except json.JSONDecodeError:
        document = None

    if (
        result.returncode != 0
        or not isinstance(document, dict)
    ):
        raise RuntimeError(
            "command did not return successful JSON"
        )

    return document


def lab_status():
    return run_json(
        [
            str(MOOS_LAB),
            "status",
        ]
    )


def busy(status):
    controller = status.get(
        "controller",
        {},
    )

    locks = status.get(
        "locks",
        {},
    )

    return (
        controller.get("active") is True
        or any(
            locks.get(name) is True
            for name in (
                "optimizer",
                "experiment",
                "batch",
            )
        )
    )


def objective(status):
    return (
        status.get("best", {})
        .get("objective_mean")
    )


def save(state, **changes):
    state.update(changes)
    state["updated_at"] = now()
    write_json(STATE, state)


def status_document():
    service = read_json(SERVICE)
    state = read_json(STATE)
    pid = service.get("pid")

    return {
        "schema_version": 1,
        "status": state.get(
            "status",
            "not_started",
        ),
        "checked_at": now(),
        "active": is_worker(pid),
        "pid": pid,
        "pause_requested": PAUSE.exists(),
        "stop_requested": STOP.exists(),
        "state": state,
        "log": str(LOG),
    }


def validate(args):
    if not 1 <= args.max_cycles <= 100:
        raise ValueError(
            "--max-cycles must be between 1 and 100"
        )

    if not 0 <= args.cooldown <= 3600:
        raise ValueError(
            "--cooldown must be between 0 and 3600"
        )

    if not 2 <= args.poll <= 60:
        raise ValueError(
            "--poll must be between 2 and 60"
        )

    if not 1 <= args.max_failures <= 10:
        raise ValueError(
            "--max-failures must be between 1 and 10"
        )


def start(args):
    validate(args)

    if not MOOS_LAB.is_file():
        raise ValueError(
            f"moos-lab not found: {MOOS_LAB}"
        )

    current_pid = read_json(
        SERVICE
    ).get("pid")

    if is_worker(current_pid):
        return {
            "status": "already_running",
            "service": status_document(),
        }

    if busy(lab_status()):
        raise ValueError(
            "lab is busy; autopilot requires "
            "an idle lab"
        )

    AUTO_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    PAUSE.unlink(missing_ok=True)
    STOP.unlink(missing_ok=True)

    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "worker",
        "--max-cycles",
        str(args.max_cycles),
        "--cooldown",
        str(args.cooldown),
        "--poll",
        str(args.poll),
        "--max-failures",
        str(args.max_failures),
    ]

    log = LOG.open(
        "a",
        encoding="utf-8",
    )

    log.write(
        f"\n===== START {now()} =====\n"
    )
    log.flush()

    try:
        process = subprocess.Popen(
            command,
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
            text=True,
        )
    finally:
        log.close()

    write_json(
        SERVICE,
        {
            "schema_version": 1,
            "pid": process.pid,
            "started_at": now(),
            "command": command,
            "log": str(LOG),
        },
    )

    time.sleep(0.5)

    return {
        "status": (
            "started"
            if is_worker(process.pid)
            else "exited_early"
        ),
        "service": status_document(),
    }


def worker(args):
    validate(args)

    AUTO_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    with LOCK.open(
        "a+",
        encoding="utf-8",
    ) as lock_file:
        try:
            fcntl.flock(
                lock_file.fileno(),
                fcntl.LOCK_EX
                | fcntl.LOCK_NB,
            )
        except BlockingIOError:
            output(
                {
                    "status": "error",
                    "error": (
                        "autopilot already running"
                    ),
                }
            )
            return 2

        state = {
            "schema_version": 1,
            "status": "starting",
            "started_at": now(),
            "updated_at": now(),
            "ended_at": None,
            "max_cycles": args.max_cycles,
            "completed_cycles": 0,
            "cooldown_seconds": args.cooldown,
            "maximum_consecutive_failures": (
                args.max_failures
            ),
            "consecutive_failures": 0,
            "current_cycle": None,
            "last_optimizer_status": None,
            "best_before": None,
            "best_after": None,
            "error": None,
        }

        write_json(STATE, state)

        try:
            state["best_before"] = objective(
                lab_status()
            )

            while (
                state["completed_cycles"]
                < args.max_cycles
            ):
                if STOP.exists():
                    save(
                        state,
                        status="stopped",
                    )
                    break

                if PAUSE.exists():
                    save(
                        state,
                        status="paused",
                    )
                    time.sleep(args.poll)
                    continue

                current = lab_status()

                if busy(current):
                    save(
                        state,
                        status="waiting_for_idle",
                    )
                    time.sleep(args.poll)
                    continue

                cycle = (
                    state["completed_cycles"] + 1
                )

                before = objective(current)

                save(
                    state,
                    status="starting_candidate",
                    current_cycle=cycle,
                )

                run_json(
                    [
                        str(MOOS_LAB),
                        "optimize-start",
                        "--max-candidates",
                        "1",
                        "--warp",
                        "10",
                        "--timeout",
                        "180",
                    ]
                )

                save(
                    state,
                    status="candidate_running",
                )

                deadline = (
                    time.monotonic() + 900
                )

                while True:
                    current = lab_status()

                    controller = current.get(
                        "controller",
                        {},
                    )

                    if not controller.get(
                        "active",
                        False,
                    ):
                        break

                    if (
                        time.monotonic()
                        >= deadline
                    ):
                        raise RuntimeError(
                            "optimizer exceeded "
                            "autopilot deadline"
                        )

                    time.sleep(args.poll)

                optimizer = current.get(
                    "optimizer",
                    {},
                )

                optimizer_status = optimizer.get(
                    "status"
                )

                after = objective(current)

                state["completed_cycles"] += 1
                state["last_optimizer_status"] = (
                    optimizer_status
                )

                if optimizer_status in {
                    "complete",
                    "search_space_exhausted",
                    "paused",
                    "stopped",
                }:
                    state[
                        "consecutive_failures"
                    ] = 0
                    state["error"] = None
                else:
                    state[
                        "consecutive_failures"
                    ] += 1

                    state["error"] = (
                        optimizer.get("error")
                        or (
                            "optimizer ended with "
                            f"status {optimizer_status}"
                        )
                    )

                save(
                    state,
                    status="cooldown",
                    current_cycle=None,
                    last_cycle={
                        "cycle": cycle,
                        "optimizer_status": (
                            optimizer_status
                        ),
                        "objective_before": before,
                        "objective_after": after,
                        "improved": (
                            isinstance(
                                before,
                                (int, float),
                            )
                            and isinstance(
                                after,
                                (int, float),
                            )
                            and after < before
                        ),
                    },
                )

                if (
                    optimizer_status
                    == "search_space_exhausted"
                ):
                    save(
                        state,
                        status=(
                            "search_space_exhausted"
                        ),
                    )
                    break

                if optimizer_status == "paused":
                    PAUSE.touch()

                    save(
                        state,
                        status="paused",
                    )
                    continue

                if optimizer_status in {
                    "stopped",
                    "aborted",
                }:
                    STOP.touch()

                    save(
                        state,
                        status="stopped",
                    )
                    break

                if (
                    state["consecutive_failures"]
                    >= args.max_failures
                ):
                    save(
                        state,
                        status="failed",
                        error=(
                            "maximum consecutive "
                            "failures reached"
                        ),
                    )
                    break

                cooldown_deadline = (
                    time.monotonic()
                    + args.cooldown
                )

                while (
                    time.monotonic()
                    < cooldown_deadline
                ):
                    if (
                        PAUSE.exists()
                        or STOP.exists()
                    ):
                        break

                    remaining = max(
                        0.0,
                        cooldown_deadline
                        - time.monotonic(),
                    )

                    time.sleep(
                        min(
                            args.poll,
                            remaining,
                        )
                    )

            if state["status"] not in {
                "stopped",
                "failed",
                "search_space_exhausted",
            }:
                save(
                    state,
                    status="complete",
                )

        except Exception as exc:
            save(
                state,
                status="error",
                error=str(exc),
            )

        try:
            state["best_after"] = objective(
                lab_status()
            )
        except RuntimeError:
            state["best_after"] = None

        state["ended_at"] = now()
        state["current_cycle"] = None

        write_json(STATE, state)
        output(state)

        if state["status"] in {
            "complete",
            "stopped",
            "search_space_exhausted",
        }:
            return 0

        return 1


def parser():
    result = argparse.ArgumentParser(
        prog="moos_autopilot.py"
    )

    actions = result.add_subparsers(
        dest="action",
        required=True,
    )

    actions.add_parser("status")
    actions.add_parser("pause")
    actions.add_parser("resume")
    actions.add_parser("stop")

    for name in (
        "start",
        "worker",
    ):
        item = actions.add_parser(name)

        item.add_argument(
            "--max-cycles",
            type=int,
            default=10,
        )

        item.add_argument(
            "--cooldown",
            type=int,
            default=60,
        )

        item.add_argument(
            "--poll",
            type=int,
            default=5,
        )

        item.add_argument(
            "--max-failures",
            type=int,
            default=2,
        )

    return result


def main():
    args = parser().parse_args()

    try:
        if args.action == "status":
            result = status_document()

        elif args.action == "start":
            result = start(args)

        elif args.action == "pause":
            AUTO_DIR.mkdir(
                parents=True,
                exist_ok=True,
            )

            PAUSE.touch()

            result = {
                "status": "pause_requested",
                "service": status_document(),
            }

        elif args.action == "resume":
            PAUSE.unlink(missing_ok=True)

            result = {
                "status": "resume_requested",
                "service": status_document(),
            }

        elif args.action == "stop":
            AUTO_DIR.mkdir(
                parents=True,
                exist_ok=True,
            )

            STOP.touch()

            result = {
                "status": "stop_requested",
                "service": status_document(),
            }

        else:
            return worker(args)

    except (
        OSError,
        RuntimeError,
        ValueError,
    ) as exc:
        output(
            {
                "status": "error",
                "error": str(exc),
            }
        )
        return 2

    output(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
