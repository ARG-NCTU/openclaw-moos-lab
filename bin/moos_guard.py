#!/usr/bin/env python3

import argparse
import datetime as dt
import fcntl
import json
import os
import signal
import time
from pathlib import Path


LAB_ROOT = Path.home() / "openclaw-moos-lab"
BIN_DIR = LAB_ROOT / "bin"
RUNS_DIR = LAB_ROOT / "runs"
OPTIMIZER_DIR = LAB_ROOT / "optimizer"

SERVICE_PATH = OPTIMIZER_DIR / "service.json"
STATE_PATH = OPTIMIZER_DIR / "state.json"
STOP_PATH = OPTIMIZER_DIR / "STOP"
REPORT_PATH = OPTIMIZER_DIR / "last_recovery.json"

LOCK_PATHS = {
    "optimizer": OPTIMIZER_DIR / "optimizer.lock",
    "experiment": LAB_ROOT / "experiment.lock",
    "batch": LAB_ROOT / "batch.lock",
}

MOOS_PROGRAMS = {
    "pShare",  # FLEET_RUNTIME_V1
    "pAntler",
    "MOOSDB",
    "pLogger",
    "uSimMarineV22",
    "pMarinePIDV22",
    "pHelmIvP",
    "uProcessWatch",
    "pNodeReporter",
    "pRealm",
    "uQueryDB",
    "uPokeDB",
    "pMarineViewer",
    "uMAC",
}

CONTROLLER_SCRIPTS = {
    (LAB_ROOT / "dashboard/fleet_service.py").resolve(),
    (BIN_DIR / "moos_optimize.py").resolve(),
    (BIN_DIR / "repeat_experiment.py").resolve(),
    (BIN_DIR / "moos_experiment.py").resolve(),
    (BIN_DIR / "moos_run_once.py").resolve(),
}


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


def print_json(value):
    print(
        json.dumps(
            value,
            ensure_ascii=False,
            indent=2,
        )
    )


def is_under(path, root):
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def process_arguments(pid):
    try:
        data = Path(
            f"/proc/{pid}/cmdline"
        ).read_bytes()
    except OSError:
        return []

    return [
        item.decode(
            "utf-8",
            errors="replace",
        )
        for item in data.split(b"\0")
        if item
    ]


def process_cwd(pid):
    try:
        return Path(
            os.readlink(f"/proc/{pid}/cwd")
        )
    except OSError:
        return None


def process_exists(pid):
    if not isinstance(pid, int) or pid < 1:
        return False

    return Path(f"/proc/{pid}").exists()


def is_optimizer_process(pid):
    arguments = process_arguments(pid)

    if not arguments:
        return False

    optimizer_path = str(
        (BIN_DIR / "moos_optimize.py").resolve()
    )

    return optimizer_path in arguments


def lock_is_held(path):
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with path.open(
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
            return True

        fcntl.flock(
            lock_file.fileno(),
            fcntl.LOCK_UN,
        )

    return False


def lock_status():
    return {
        name: lock_is_held(path)
        for name, path in LOCK_PATHS.items()
    }


def find_lab_processes():
    processes = []

    for proc_path in Path("/proc").iterdir():
        if not proc_path.name.isdigit():
            continue

        pid = int(proc_path.name)

        if pid == os.getpid():
            continue

        arguments = process_arguments(pid)

        if not arguments:
            continue

        cwd = process_cwd(pid)
        first_program = Path(
            arguments[0]
        ).name

        matched = False
        process_type = None

        if (
            first_program in MOOS_PROGRAMS
            and cwd is not None
            and is_under(cwd, RUNS_DIR)
        ):
            matched = True
            process_type = "moos"

        if not matched:
            for argument in arguments[1:4]:
                argument_path = Path(
                    argument
                ).expanduser()

                if not argument_path.is_absolute():
                    continue

                try:
                    resolved = (
                        argument_path.resolve()
                    )
                except OSError:
                    continue

                if resolved in CONTROLLER_SCRIPTS:
                    if resolved.name == "fleet_service.py" and "_worker" not in arguments:
                        continue
                    matched = True
                    process_type = "controller"
                    break

        if not matched:
            continue

        processes.append(
            {
                "pid": pid,
                "type": process_type,
                "program": first_program,
                "command": arguments,
                "cwd": (
                    str(cwd)
                    if cwd is not None
                    else None
                ),
            }
        )

    processes.sort(
        key=lambda item: item["pid"]
    )

    return processes


def terminate_lab_processes(processes):
    target_pids = {
        item["pid"]
        for item in processes
    }

    terminated = []
    force_killed = []

    for pid in sorted(target_pids):
        try:
            os.kill(pid, signal.SIGTERM)
            terminated.append(pid)
        except ProcessLookupError:
            pass
        except PermissionError:
            pass

    deadline = time.time() + 5.0

    while time.time() < deadline:
        current = {
            item["pid"]
            for item in find_lab_processes()
        }

        remaining = target_pids & current

        if not remaining:
            break

        time.sleep(0.25)

    current = {
        item["pid"]
        for item in find_lab_processes()
    }

    remaining = target_pids & current

    for pid in sorted(remaining):
        try:
            os.kill(pid, signal.SIGKILL)
            force_killed.append(pid)
        except ProcessLookupError:
            pass
        except PermissionError:
            pass

    time.sleep(0.5)

    final_processes = find_lab_processes()

    return {
        "term_signaled": terminated,
        "force_killed": force_killed,
        "remaining_processes": final_processes,
    }


def mark_optimizer_state(status, message):
    state = load_json(STATE_PATH)

    if state.get("status") != "running":
        return

    state["status"] = status
    state["ended_at"] = now()
    state["error"] = message

    write_json(STATE_PATH, state)


def status_document():
    service = load_json(SERVICE_PATH)
    controller_pid = service.get("pid")

    controller_active = (
        is_optimizer_process(controller_pid)
    )

    locks = lock_status()
    processes = find_lab_processes()

    return {
        "schema_version": 1,
        "status": "ok",
        "checked_at": now(),
        "controller": {
            "pid": controller_pid,
            "active": controller_active,
        },
        "locks": locks,
        "lab_process_count": len(processes),
        "lab_processes": processes,
        "safe_to_recover": (
            not controller_active
            and not any(locks.values())
        ),
    }


def recover():
    before = status_document()

    if before["controller"]["active"]:
        return {
            "schema_version": 1,
            "status": "refused",
            "error": (
                "optimizer is active; use graceful "
                "stop or emergency-stop"
            ),
            "before": before,
        }, 2

    if any(before["locks"].values()):
        return {
            "schema_version": 1,
            "status": "refused",
            "error": (
                "an experiment lock is active; "
                "recovery was not attempted"
            ),
            "before": before,
        }, 2

    cleanup = terminate_lab_processes(
        before["lab_processes"]
    )

    mark_optimizer_state(
        "recovered_after_interruption",
        "orphaned lab processes were recovered",
    )

    report = {
        "schema_version": 1,
        "status": (
            "recovered"
            if not cleanup[
                "remaining_processes"
            ]
            else "incomplete"
        ),
        "action": "recover",
        "performed_at": now(),
        "before": before,
        "cleanup": cleanup,
        "after": status_document(),
    }

    write_json(REPORT_PATH, report)

    return report, (
        0
        if report["status"] == "recovered"
        else 1
    )


def emergency_stop():
    STOP_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )
    STOP_PATH.touch()

    before = status_document()
    service = load_json(SERVICE_PATH)

    controller_pid = service.get("pid")
    expected_group = service.get(
        "process_group_id"
    )

    group_term_sent = False
    group_kill_sent = False

    if is_optimizer_process(controller_pid):
        try:
            actual_group = os.getpgid(
                controller_pid
            )
        except (ProcessLookupError, PermissionError):
            actual_group = None

        if (
            isinstance(expected_group, int)
            and expected_group > 1
            and actual_group == expected_group
        ):
            try:
                os.killpg(
                    expected_group,
                    signal.SIGTERM,
                )
                group_term_sent = True
            except ProcessLookupError:
                pass

            deadline = time.time() + 5.0

            while (
                time.time() < deadline
                and is_optimizer_process(
                    controller_pid
                )
            ):
                time.sleep(0.25)

            if is_optimizer_process(
                controller_pid
            ):
                try:
                    os.killpg(
                        expected_group,
                        signal.SIGKILL,
                    )
                    group_kill_sent = True
                except ProcessLookupError:
                    pass

    remaining_before_cleanup = (
        find_lab_processes()
    )

    cleanup = terminate_lab_processes(
        remaining_before_cleanup
    )

    mark_optimizer_state(
        "aborted",
        "optimizer was terminated by emergency-stop",
    )

    service["emergency_stopped_at"] = now()
    service["last_action"] = "emergency-stop"
    write_json(SERVICE_PATH, service)

    report = {
        "schema_version": 1,
        "status": (
            "stopped"
            if not cleanup[
                "remaining_processes"
            ]
            else "incomplete"
        ),
        "action": "emergency-stop",
        "performed_at": now(),
        "group_term_sent": group_term_sent,
        "group_kill_sent": group_kill_sent,
        "before": before,
        "cleanup": cleanup,
        "after": status_document(),
    }

    write_json(REPORT_PATH, report)

    return report, (
        0
        if report["status"] == "stopped"
        else 1
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=[
            "status",
            "recover",
            "emergency-stop",
        ],
    )

    args = parser.parse_args()

    if args.action == "status":
        document = status_document()
        return_code = 0

    elif args.action == "recover":
        document, return_code = recover()

    else:
        document, return_code = (
            emergency_stop()
        )

    print_json(document)
    return return_code


if __name__ == "__main__":
    raise SystemExit(main())

