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
import contextlib
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import uuid


DASHBOARD_DIR = Path(__file__).resolve().parent
LAB_ROOT = DASHBOARD_DIR.parent
BIN_DIR = LAB_ROOT / "bin"

MOOS_LAB = BIN_DIR / "moos-lab"
EXPERIMENT = BIN_DIR / "moos_experiment.py"
REPEATER = BIN_DIR / "repeat_experiment.py"

POLICY_PATH = (
    LAB_ROOT / "config" / "parameter_policy.json"
)

CANDIDATE_DIR = DASHBOARD_DIR / "candidates"
LOG_DIR = DASHBOARD_DIR / "logs"
JOB_DIR = LOG_DIR / "jobs"

STATE_PATH = (
    LOG_DIR / "experiment_service.json"
)

SERVICE_LOCK = (
    LOG_DIR / "experiment_service.lock"
)

ACTIVE_STATUSES = {
    "starting",
    "running",
    "stopping",
}


def now_iso():
    return (
        dt.datetime.now()
        .astimezone()
        .isoformat(timespec="seconds")
    )


def print_json(document):
    print(
        json.dumps(
            document,
            ensure_ascii=False,
            indent=2,
        )
    )


def load_json(path):
    try:
        document = json.loads(
            path.read_text(encoding="utf-8")
        )
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"invalid JSON file: {path}: {exc}"
        ) from exc

    if not isinstance(document, dict):
        raise ValueError(
            f"JSON root must be an object: {path}"
        )

    return document


def atomic_write_json(path, document):
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary = path.with_name(
        path.name + ".tmp"
    )

    temporary.write_text(
        json.dumps(
            document,
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )

    temporary.replace(path)


@contextlib.contextmanager
def state_lock():
    LOG_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    with SERVICE_LOCK.open(
        "a+",
        encoding="utf-8",
    ) as lock_file:
        fcntl.flock(
            lock_file.fileno(),
            fcntl.LOCK_EX,
        )

        try:
            yield
        finally:
            fcntl.flock(
                lock_file.fileno(),
                fcntl.LOCK_UN,
            )


def read_state():
    return load_json(STATE_PATH)


def write_state(state):
    state["updated_at"] = now_iso()
    atomic_write_json(
        STATE_PATH,
        state,
    )


def pid_alive(pid):
    if not isinstance(pid, int) or pid < 2:
        return False

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True

    try:
        fields = Path(
            f"/proc/{pid}/stat"
        ).read_text(
            encoding="utf-8"
        ).split()
    except (
        FileNotFoundError,
        PermissionError,
        OSError,
    ):
        return True

    return (
        len(fields) < 3
        or fields[2] != "Z"
    )


def process_cmdline(pid):
    if not isinstance(pid, int):
        return []

    try:
        raw = Path(
            f"/proc/{pid}/cmdline"
        ).read_bytes()
    except (
        FileNotFoundError,
        PermissionError,
        OSError,
    ):
        return []

    return [
        item.decode(
            "utf-8",
            errors="replace",
        )
        for item in raw.split(b"\0")
        if item
    ]


def expected_script(state):
    if state.get("mode") == "repeat":
        return REPEATER

    return EXPERIMENT


def verified_job_process(state):
    pid = state.get("pid")

    if not pid_alive(pid):
        return False

    command_text = "\0".join(
        process_cmdline(pid)
    )

    required = [
        str(expected_script(state)),
        str(state.get("candidate_path", "")),
    ]

    return all(
        value and value in command_text
        for value in required
    )


def path_within(path, directory):
    try:
        path.relative_to(directory)
        return True
    except ValueError:
        return False


def validate_candidate(candidate_path):
    candidate_path = (
        candidate_path
        .expanduser()
        .resolve()
    )

    candidate_root = (
        CANDIDATE_DIR.resolve()
    )

    if not path_within(
        candidate_path,
        candidate_root,
    ):
        raise ValueError(
            "candidate must be inside "
            "dashboard/candidates"
        )

    if not candidate_path.is_file():
        raise ValueError(
            f"candidate not found: "
            f"{candidate_path}"
        )

    candidate = load_json(
        candidate_path
    )

    if candidate.get(
        "schema_version"
    ) != 1:
        raise ValueError(
            "candidate schema_version "
            "must be 1"
        )

    name = candidate.get("name")

    if (
        not isinstance(name, str)
        or not name.strip()
    ):
        raise ValueError(
            "candidate must contain name"
        )

    parameters = candidate.get(
        "parameters"
    )

    if not isinstance(
        parameters,
        dict,
    ):
        raise ValueError(
            "candidate must contain "
            "parameters"
        )

    policy = load_json(
        POLICY_PATH
    )

    specifications = policy.get(
        "parameters"
    )

    if not isinstance(
        specifications,
        dict,
    ):
        raise ValueError(
            "invalid parameter policy"
        )

    expected_names = set(
        specifications
    )

    received_names = set(
        parameters
    )

    missing = (
        expected_names
        - received_names
    )

    unknown = (
        received_names
        - expected_names
    )

    if missing:
        raise ValueError(
            "candidate missing parameters: "
            + ", ".join(sorted(missing))
        )

    if unknown:
        raise ValueError(
            "candidate contains unknown "
            "parameters: "
            + ", ".join(sorted(unknown))
        )

    for name, specification in (
        specifications.items()
    ):
        value = parameters[name]

        if (
            isinstance(value, bool)
            or not isinstance(
                value,
                (int, float),
            )
        ):
            raise ValueError(
                f"{name} must be numeric"
            )

        minimum = specification.get(
            "minimum"
        )

        maximum = specification.get(
            "maximum"
        )

        if (
            minimum is not None
            and value < minimum
        ):
            raise ValueError(
                f"{name} is below minimum"
            )

        if (
            maximum is not None
            and value > maximum
        ):
            raise ValueError(
                f"{name} is above maximum"
            )

    if (
        parameters[
            "survey_slip_radius"
        ]
        <
        parameters[
            "survey_capture_radius"
        ]
    ):
        raise ValueError(
            "survey_slip_radius must be "
            "greater than or equal to "
            "survey_capture_radius"
        )

    return (
        candidate_path,
        candidate,
    )


def run_json(command, timeout=30):
    try:
        completed = subprocess.run(
            command,
            cwd=LAB_ROOT,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise ValueError(
            "command timed out"
        )

    try:
        document = json.loads(
            completed.stdout
        )
    except json.JSONDecodeError:
        raise ValueError(
            "command did not return JSON: "
            + completed.stderr.strip()
        )

    if not isinstance(document, dict):
        raise ValueError(
            "command returned invalid JSON"
        )

    return (
        document,
        completed.returncode,
    )


def ensure_lab_idle():
    status, returncode = run_json(
        [str(MOOS_LAB), "status"]
    )

    if returncode != 0:
        raise ValueError(
            "moos-lab status failed"
        )

    if status.get("status") != "idle":
        raise ValueError(
            "lab is not idle: "
            + str(status.get("status"))
        )

    controller = status.get(
        "controller"
    )

    if (
        isinstance(controller, dict)
        and controller.get("active")
    ):
        raise ValueError(
            "optimizer is active"
        )

    locks = status.get("locks")

    if isinstance(locks, dict):
        held = [
            name
            for name, value
            in locks.items()
            if value is True
        ]

        if held:
            raise ValueError(
                "lab lock is held: "
                + ", ".join(sorted(held))
            )

    autopilot, _ = run_json(
        [
            str(MOOS_LAB),
            "autopilot-status",
        ]
    )

    if autopilot.get("status") in {
        "starting",
        "running",
        "paused",
        "stopping",
    }:
        raise ValueError(
            "autopilot is active"
        )


def parse_result(path_value):
    if not isinstance(
        path_value,
        str,
    ):
        return None

    try:
        document = json.loads(
            Path(path_value).read_text(
                encoding="utf-8"
            )
        )
    except (
        FileNotFoundError,
        json.JSONDecodeError,
    ):
        return None

    if isinstance(document, dict):
        return document

    return None


def error_tail(path_value):
    if not isinstance(
        path_value,
        str,
    ):
        return ""

    try:
        text = Path(
            path_value
        ).read_text(
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        return ""

    return text[-4000:]


def refresh_state(state):
    if (
        not state
        or state.get("status")
        not in ACTIVE_STATUSES
    ):
        return state

    if pid_alive(
        state.get("pid")
    ):
        return state

    result = parse_result(
        state.get("stdout_path")
    )

    state["result"] = result
    state["ended_at"] = (
        state.get("ended_at")
        or now_iso()
    )

    if state.get(
        "stop_requested"
    ):
        state["status"] = "stopped"
        state["stop_reason"] = "user_requested"
        state["error"] = None

    elif result is not None:
        result_status = str(
            result.get("status", "")
        ).lower()

        if result_status in {
            "error",
            "failed",
            "failure",
        }:
            state["status"] = "failed"
        else:
            state["status"] = "complete"

    else:
        state["status"] = "failed"
        state["error"] = (
            error_tail(
                state.get(
                    "stderr_path"
                )
            )
            or
            "experiment ended without "
            "valid JSON output"
        )

    write_state(state)
    return state


def public_state(state):
    if not state:
        return {
            "schema_version": 1,
            "status": "idle",
            "active": False,
            "job": None,
        }

    status = state.get("status")

    fields = (
        "job_id",
        "mode",
        "status",
        "candidate_name",
        "parameters",
        "warp",
        "timeout",
        "repeats",
        "max_failures",
        "min_repeats",
        "requested_at",
        "started_at",
        "ended_at",
        "stop_requested",
        "stop_reason",
        "result",
        "error",
        "recovery",
        "stdout_path",
        "stderr_path",
    )

    return {
        "schema_version": 1,
        "status": status,
        "active": (
            status in ACTIVE_STATUSES
        ),
        "job": {
            name: state.get(name)
            for name in fields
        },
    }


def status_action():
    with state_lock():
        state = refresh_state(
            read_state()
        )

        return public_state(state)


def build_command(
    args,
    candidate_path,
):
    if args.mode == "single":
        return [
            sys.executable,
            str(EXPERIMENT),
            "--params",
            str(candidate_path),
            "--warp",
            str(args.warp),
            "--timeout",
            str(args.timeout),
        ]

    return [
        sys.executable,
        str(REPEATER),
        "--params",
        str(candidate_path),
        "--repeats",
        str(args.repeats),
        "--max-failures",
        str(args.max_failures),
        "--warp",
        str(args.warp),
        "--timeout",
        str(args.timeout),
        "--min-repeats",
        str(args.min_repeats),
    ]


def start_action(args):
    if not EXPERIMENT.is_file():
        raise ValueError(
            "moos_experiment.py not found"
        )

    if not REPEATER.is_file():
        raise ValueError(
            "repeat_experiment.py not found"
        )

    if not 1 <= args.warp <= 100:
        raise ValueError(
            "warp must be between 1 and 100"
        )

    if not 30 <= args.timeout <= 3600:
        raise ValueError(
            "timeout must be between "
            "30 and 3600"
        )

    if not 1 <= args.repeats <= 20:
        raise ValueError(
            "repeats must be between 1 and 20"
        )

    if not 1 <= args.max_failures <= 10:
        raise ValueError(
            "max-failures must be "
            "between 1 and 10"
        )

    if not (
        1
        <= args.min_repeats
        <= args.repeats
    ):
        raise ValueError(
            "min-repeats must be between "
            "1 and repeats"
        )

    (
        candidate_path,
        candidate,
    ) = validate_candidate(
        args.candidate
    )

    with state_lock():
        previous = refresh_state(
            read_state()
        )

        if (
            previous.get("status")
            in ACTIVE_STATUSES
        ):
            raise ValueError(
                "an experiment job is "
                "already active"
            )

        ensure_lab_idle()

        job_id = (
            dt.datetime.now().strftime(
                "%Y%m%d_%H%M%S"
            )
            + "_"
            + uuid.uuid4().hex[:8]
        )

        job_directory = (
            JOB_DIR / job_id
        )

        job_directory.mkdir(
            parents=True,
            exist_ok=False,
        )

        stdout_path = (
            job_directory
            / "stdout.json"
        )

        stderr_path = (
            job_directory
            / "stderr.log"
        )

        command = build_command(
            args,
            candidate_path,
        )

        state = {
            "schema_version": 1,
            "job_id": job_id,
            "mode": args.mode,
            "status": "starting",
            "pid": None,
            "pgid": None,
            "candidate_path": str(
                candidate_path
            ),
            "candidate_name": (
                candidate.get("name")
            ),
            "parameters": (
                candidate.get(
                    "parameters"
                )
            ),
            "command": command,
            "warp": args.warp,
            "timeout": args.timeout,
            "repeats": (
                args.repeats
                if args.mode == "repeat"
                else None
            ),
            "max_failures": (
                args.max_failures
                if args.mode == "repeat"
                else None
            ),
            "min_repeats": (
                args.min_repeats
                if args.mode == "repeat"
                else None
            ),
            "requested_at": now_iso(),
            "started_at": None,
            "ended_at": None,
            "stop_requested": False,
            "stop_reason": None,
            "result": None,
            "error": None,
            "recovery": None,
            "stdout_path": str(
                stdout_path
            ),
            "stderr_path": str(
                stderr_path
            ),
        }

        write_state(state)

        with stdout_path.open(
            "w",
            encoding="utf-8",
        ) as stdout_file, stderr_path.open(
            "w",
            encoding="utf-8",
        ) as stderr_file:
            process = subprocess.Popen(
                command,
                cwd=LAB_ROOT,
                stdin=subprocess.DEVNULL,
                stdout=stdout_file,
                stderr=stderr_file,
                text=True,
                start_new_session=True,
                close_fds=True,
            )

        state["pid"] = process.pid
        state["pgid"] = process.pid
        state["status"] = "running"
        state["started_at"] = now_iso()

        write_state(state)

        return public_state(state)


def wait_for_exit(pid, timeout):
    deadline = (
        time.monotonic()
        + timeout
    )

    while (
        time.monotonic()
        < deadline
    ):
        if not pid_alive(pid):
            return True

        time.sleep(0.25)

    return not pid_alive(pid)


def signal_job(
    state,
    signal_number,
):
    if not verified_job_process(
        state
    ):
        return False

    pgid = state.get("pgid")

    if (
        not isinstance(pgid, int)
        or pgid < 2
    ):
        return False

    try:
        os.killpg(
            pgid,
            signal_number,
        )
    except ProcessLookupError:
        return True

    return True


def stop_action():
    with state_lock():
        state = refresh_state(
            read_state()
        )

        if (
            state.get("status")
            not in ACTIVE_STATUSES
        ):
            result = public_state(
                state
            )

            result["message"] = (
                "no active experiment job"
            )

            return result

        if not verified_job_process(
            state
        ):
            raise ValueError(
                "refusing to signal an "
                "unverified process"
            )

        state["status"] = "stopping"
        state["stop_requested"] = True
        state["stop_reason"] = "user_requested"
        state["stop_requested_at"] = (
            now_iso()
        )

        write_state(state)

    pid = state["pid"]

    signal_sent = signal_job(
        state,
        signal.SIGINT,
    )

    if (
        signal_sent
        and not wait_for_exit(pid, 15)
    ):
        signal_job(
            state,
            signal.SIGTERM,
        )

        if not wait_for_exit(pid, 5):
            signal_job(
                state,
                signal.SIGKILL,
            )

            wait_for_exit(pid, 3)

    recovery = None

    try:
        (
            recovery_document,
            recovery_code,
        ) = run_json(
            [
                str(MOOS_LAB),
                "recover",
            ],
            timeout=30,
        )

        recovery = {
            "returncode": recovery_code,
            "data": recovery_document,
        }

    except ValueError as exc:
        recovery = {
            "returncode": None,
            "error": str(exc),
        }

    with state_lock():
        final = read_state()

        if (
            final.get("job_id")
            == state.get("job_id")
        ):
            final["status"] = "stopped"
            final["ended_at"] = now_iso()
            final["result"] = parse_result(
                final.get("stdout_path")
            )
            final["error"] = None
            final["stop_reason"] = (
                "user_requested"
            )
            final["recovery"] = recovery

            write_state(final)

        result = public_state(final)
        result["signal_sent"] = (
            signal_sent
        )

        return result


def build_parser():
    parser = argparse.ArgumentParser(
        prog="experiment-service"
    )

    subparsers = (
        parser.add_subparsers(
            dest="action",
            required=True,
        )
    )

    subparsers.add_parser("status")
    subparsers.add_parser("stop")

    start = subparsers.add_parser(
        "start"
    )

    start.add_argument(
        "--mode",
        choices=(
            "single",
            "repeat",
        ),
        required=True,
    )

    start.add_argument(
        "--candidate",
        type=Path,
        required=True,
    )

    start.add_argument(
        "--warp",
        type=int,
        default=10,
    )

    start.add_argument(
        "--timeout",
        type=int,
        default=180,
    )

    start.add_argument(
        "--repeats",
        type=int,
        default=3,
    )

    start.add_argument(
        "--max-failures",
        type=int,
        default=2,
    )

    start.add_argument(
        "--min-repeats",
        type=int,
        default=3,
    )

    return parser


def main():
    CANDIDATE_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    JOB_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    args = build_parser().parse_args()

    try:
        if args.action == "status":
            result = status_action()

        elif args.action == "start":
            result = start_action(args)

        elif args.action == "stop":
            result = stop_action()

        else:
            raise ValueError(
                "unknown action"
            )

    except ValueError as exc:
        print_json(
            {
                "ok": False,
                "status": "error",
                "error": str(exc),
            }
        )

        return 2

    print_json(
        {
            "ok": True,
            **result,
        }
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
