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
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path


LAB_ROOT = Path.home() / "openclaw-moos-lab"
TEMPLATE_DIR = LAB_ROOT / "missions" / "s1_alpha_headless"
RUNS_DIR = LAB_ROOT / "runs"
VIEWER_STATE_PATH = (
    LAB_ROOT / "dashboard" / "logs"
    / "viewer" / "state.json"
)

PROCESS_PATTERN = (
    "MOOSDB|pAntler|pMarineViewer|pHelmIvP|pMarineSim|"
    "uSimMarineV22|pMarinePIDV22|pLogger|uProcessWatch|"
    "pNodeReporter|pRealm|uMAC"
)


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def save_state(path, state):
    temp_path = path.with_suffix(".tmp")
    temp_path.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temp_path.replace(path)


def managed_viewer_pid():
    try:
        state = json.loads(
            VIEWER_STATE_PATH.read_text(
                encoding="utf-8"
            )
        )
    except (
        FileNotFoundError,
        json.JSONDecodeError,
        OSError,
    ):
        return None

    processes = state.get("processes")

    if not isinstance(processes, dict):
        return None

    viewer = processes.get("viewer")

    if not isinstance(viewer, dict):
        return None

    pid = viewer.get("pid")

    if (
        isinstance(pid, bool)
        or not isinstance(pid, int)
        or pid < 1
    ):
        return None

    command_path = (
        Path("/proc") / str(pid) / "cmdline"
    )

    try:
        command = command_path.read_bytes().replace(
            b"\x00",
            b" ",
        ).decode(
            "utf-8",
            errors="replace",
        )
    except OSError:
        return None

    if "pMarineViewer" not in command:
        return None

    return pid


def find_active_moos():
    result = subprocess.run(
        ["pgrep", "-af", PROCESS_PATTERN],
        text=True,
        capture_output=True,
    )

    if result.returncode != 0:
        return ""

    allowed_viewer_pid = managed_viewer_pid()
    blocked_lines = []

    for raw_line in result.stdout.splitlines():
        line = raw_line.strip()

        if not line:
            continue

        fields = line.split(maxsplit=1)

        try:
            pid = int(fields[0])
        except (ValueError, IndexError):
            blocked_lines.append(line)
            continue

        command = (
            fields[1]
            if len(fields) > 1
            else ""
        )

        if (
            allowed_viewer_pid is not None
            and pid == allowed_viewer_pid
            and "pMarineViewer" in command
        ):
            continue

        blocked_lines.append(line)

    return "\n".join(blocked_lines)

def run_and_log(name, command, run_dir, env, timeout):
    log_path = run_dir / f"{name}.log"

    try:
        result = subprocess.run(
            command,
            cwd=run_dir,
            env=env,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
        output = (result.stdout or "") + (result.stderr or "")
        log_path.write_text(output, encoding="utf-8")
        return result
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""

        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")

        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")

        log_path.write_text(stdout + stderr, encoding="utf-8")
        raise

def process_group_exists(process_group_id):
    try:
        os.killpg(process_group_id, 0)
        return True
    except ProcessLookupError:
        return False


def stop_process_group(process_group_id):
    try:
        os.killpg(process_group_id, signal.SIGTERM)
    except ProcessLookupError:
        return

    deadline = time.time() + 5

    while time.time() < deadline:
        if not process_group_exists(process_group_id):
            return
        time.sleep(0.25)

    try:
        os.killpg(process_group_id, signal.SIGKILL)
    except ProcessLookupError:
        pass


def extract_summary(alog_path):
    if alog_path is None:
        return None

    last_summary = None

    for line in alog_path.read_text(
        encoding="utf-8",
        errors="ignore",
    ).splitlines():
        stripped = line.strip()

        if not stripped or stripped.startswith("%"):
            continue

        fields = stripped.split()

        if "SUMMARY" in fields:
            last_summary = stripped

    return last_summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--warp", type=int, default=10)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument(
        "--params",
        type=Path,
        default=None,
        help="JSON candidate parameter file",
    )
    args = parser.parse_args()
    # MISSION_RUNNER_V1
    from mission_support import runner_mission
    template_dir, mission_id, mission_context = runner_mission(
        LAB_ROOT,
        args.params,
    )

    if args.warp < 1:
        print("ERROR: --warp must be at least 1", file=sys.stderr)
        return 2

    if args.timeout < 10:
        print("ERROR: --timeout must be at least 10 seconds", file=sys.stderr)
        return 2

    params_path = None
    parameter_applier = LAB_ROOT / "bin" / "apply_parameters.py"

    if args.params is not None:
        params_path = args.params.expanduser().resolve()

        if not params_path.is_file():
            print(
                f"ERROR: parameter file not found: {params_path}",
                file=sys.stderr,
            )
            return 2

        if not parameter_applier.is_file():
            print(
                f"ERROR: parameter applier not found: {parameter_applier}",
                file=sys.stderr,
            )
            return 2

    active_processes = find_active_moos()

    if active_processes:
        print("ERROR: existing MOOS processes detected:", file=sys.stderr)
        print(active_processes, file=sys.stderr)
        return 2

    alpha_moos = template_dir / "alpha.moos"
    alpha_bhv = template_dir / "alpha.bhv"

    if not alpha_moos.is_file() or not alpha_bhv.is_file():
        print("ERROR: headless mission template is incomplete", file=sys.stderr)
        return 2

    run_id = dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True)

    run_moos = run_dir / "alpha.moos"
    run_bhv = run_dir / "alpha.bhv"

    shutil.copy2(alpha_moos, run_moos)
    shutil.copy2(alpha_bhv, run_bhv)

    parameter_application = None
    candidate_copy = None

    def fail_parameter_preparation(message):
        failure_state = {
            "run_id": run_id,
            "mission": mission_id,
            "mission_context": mission_context,
            "status": "error",
            "started_at": now(),
            "ended_at": now(),
            "time_warp": args.warp,
            "wall_timeout_seconds": args.timeout,
            "server_port": 9100,
            "run_directory": str(run_dir),
            "candidate_name": None,
            "parameter_file": (
                str(candidate_copy)
                if candidate_copy
                else None
            ),
            "parameters": None,
            "parameter_application": None,
            "pAntler_pid": None,
            "alog": None,
            "summary": None,
            "error": message,
        }

        save_state(run_dir / "state.json", failure_state)
        print(
            json.dumps(
                failure_state,
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    if params_path is not None:
        candidate_copy = run_dir / "candidate.json"
        shutil.copy2(params_path, candidate_copy)

        apply_command = [
            sys.executable,
            str(parameter_applier),
            "--source",
            str(alpha_bhv),
            "--output",
            str(run_bhv),
            "--params",
            str(candidate_copy),
            "--force",
        ]

        try:
            apply_result = subprocess.run(
                apply_command,
                text=True,
                capture_output=True,
                timeout=20,
            )
        except subprocess.TimeoutExpired:
            return fail_parameter_preparation(
                "parameter application timed out"
            )

        apply_log = (
            "STDOUT:\n"
            + (apply_result.stdout or "")
            + "\nSTDERR:\n"
            + (apply_result.stderr or "")
        )

        (run_dir / "parameter_apply.log").write_text(
            apply_log,
            encoding="utf-8",
        )

        if apply_result.returncode != 0:
            detail = (
                apply_result.stderr.strip()
                or apply_result.stdout.strip()
                or "unknown parameter application error"
            )

            return fail_parameter_preparation(detail)

        try:
            parameter_application = json.loads(
                apply_result.stdout
            )
        except json.JSONDecodeError:
            return fail_parameter_preparation(
                "parameter applier did not return valid JSON"
            )

        if (
            not isinstance(parameter_application, dict)
            or parameter_application.get("status") != "prepared"
        ):
            return fail_parameter_preparation(
                "parameter applier returned an invalid result"
            )

    moos_text = run_moos.read_text(encoding="utf-8")
    moos_text = moos_text.replace(
        "MOOSTimeWarp = 1",
        f"MOOSTimeWarp = {args.warp}",
    )
    run_moos.write_text(moos_text, encoding="utf-8")
    state_path = run_dir / "state.json"

    state = {
        "run_id": run_id,
        "mission": mission_id,
            "mission_context": mission_context,
        "status": "starting",
        "started_at": now(),
        "ended_at": None,
        "time_warp": args.warp,
        "wall_timeout_seconds": args.timeout,
        "server_port": 9100,
        "run_directory": str(run_dir),
        "candidate_name": (
            parameter_application.get("candidate_name")
            if parameter_application
            else None
        ),
        "parameter_file": (
            str(candidate_copy)
            if candidate_copy
            else None
        ),
        "parameters": (
            parameter_application.get("parameters")
            if parameter_application
            else None
        ),
        "parameter_application": parameter_application,
        "pAntler_pid": None,
        "alog": None,
        "summary": None,
        "error": None,
    }

    save_state(state_path, state)

    env = os.environ.copy()
    moos_bin = str(Path.home() / "moos-ivp" / "bin")
    env["PATH"] = moos_bin + os.pathsep + env.get("PATH", "")

    antler_process = None

    try:
        antler_log_path = run_dir / "pAntler.log"

        with antler_log_path.open("w", encoding="utf-8") as antler_log:
            antler_process = subprocess.Popen(
                [
                    "pAntler",
                    "alpha.moos",
                ],
                cwd=run_dir,
                env=env,
                stdout=antler_log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                text=True,
            )

        state["pAntler_pid"] = antler_process.pid
        state["status"] = "waiting_for_moosdb"
        save_state(state_path, state)

        ready = run_and_log(
            "ready",
            [
                "uQueryDB",
                "alpha.moos",
                "--condition=IVPHELM_STATE=PARK",
                "--wait=60",
            ],
            run_dir,
            env,
            timeout=30,
        )

        if ready.returncode != 0:
            raise RuntimeError("pHelmIvP did not become ready")

        deploy = run_and_log(
            "deploy",
            [
                "uPokeDB",
                "alpha.moos",
                "--quiet",
                "DEPLOY=true",
                "MOOS_MANUAL_OVERRIDE=false",
                "RETURN=false",
            ],
            run_dir,
            env,
            timeout=20,
        )

        if deploy.returncode != 0:
            raise RuntimeError("automatic DEPLOY failed")

        state["status"] = "running"
        state["deployed_at"] = now()
        save_state(state_path, state)

        database_wait = (args.timeout * args.warp) + 60

        completed = run_and_log(
            "completion",
            [
                "uQueryDB",
                "alpha.moos",
                "--condition=MISSION=complete",
                f"--wait={database_wait}",
            ],
            run_dir,
            env,
            timeout=args.timeout + 10,
        )

        if completed.returncode == 0:
            state["status"] = "complete"
        else:
            state["status"] = "timeout"
            state["error"] = "MISSION=complete was not received"

    except subprocess.TimeoutExpired:
        state["status"] = "timeout"
        state["error"] = "runner wall-clock timeout"

    except Exception as exc:
        state["status"] = "error"
        state["error"] = str(exc)

    finally:
        if antler_process is not None:
            time.sleep(2)
            stop_process_group(antler_process.pid)

        alog_files = sorted(run_dir.glob("MOOSLog_*/*.alog"))
        alog_path = alog_files[-1] if alog_files else None

        state["ended_at"] = now()
        state["alog"] = str(alog_path) if alog_path else None
        state["summary"] = extract_summary(alog_path)

        save_state(state_path, state)

    print(json.dumps(state, ensure_ascii=False, indent=2))

    if state["status"] == "complete":
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
