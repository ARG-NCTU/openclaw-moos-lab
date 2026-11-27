#!/usr/bin/env python3

"""Run one guarded MOOS-IvP experiment and analyze its output."""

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
import os
import subprocess
import sys
from pathlib import Path


LAB_ROOT = Path(
    os.environ.get("OPENCLAW_MOOS_LAB_ROOT", Path.home() / "openclaw-moos-lab")
).expanduser()
BIN_DIR = LAB_ROOT / "bin"
RUNNER = BIN_DIR / "moos_run_once.py"
ANALYZER = BIN_DIR / "analyze_run.py"
LOCK_PATH = LAB_ROOT / "experiment.lock"
LATEST_PATH = LAB_ROOT / "latest_experiment.json"


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def write_json(path, data):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def extract_last_json(text):
    stripped = text.strip()
    if stripped:
        try:
            value = json.loads(stripped)
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            pass

    decoder = json.JSONDecoder()
    objects = []
    for index, character in enumerate(text):
        if character != "{":
            continue
        try:
            value, end = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            objects.append((end, index, value))
    if not objects:
        return None
    return max(objects, key=lambda item: (item[0], item[1]))[2]


def command_result(command, timeout):
    try:
        process = subprocess.run(
            command,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
        return {
            "returncode": process.returncode,
            "stdout": process.stdout or "",
            "stderr": process.stderr or "",
            "timed_out": False,
        }
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        return {
            "returncode": None,
            "stdout": stdout,
            "stderr": stderr,
            "timed_out": True,
        }


def save_command_log(run_dir, name, command_data):
    output = command_data["stdout"]
    if command_data["stderr"]:
        output += "\n--- stderr ---\n" + command_data["stderr"]
    (run_dir / name).write_text(output, encoding="utf-8")


def error_document(message, started_at, **extra):
    document = {
        "schema_version": 1,
        "status": "error",
        "successful": False,
        "started_at": started_at,
        "ended_at": now(),
        "error": message,
    }
    document.update(extra)
    return document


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

    if args.warp < 1 or args.timeout < 10:
        print("ERROR: invalid --warp or --timeout", file=sys.stderr)
        return 2

    params_path = None

    if args.params is not None:
        params_path = args.params.expanduser().resolve()

        if not params_path.is_file():
            print(
                f"ERROR: parameter file not found: {params_path}",
                file=sys.stderr,
            )
            return 2

    missing = [str(path) for path in (RUNNER, ANALYZER) if not path.is_file()]
    if missing:
        print("ERROR: missing required file(s): " + ", ".join(missing), file=sys.stderr)
        return 2

    LAB_ROOT.mkdir(parents=True, exist_ok=True)
    started_at = now()

    with LOCK_PATH.open("a+", encoding="utf-8") as lock_file:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            document = error_document(
                "another experiment is already running",
                started_at,
                lock_file=str(LOCK_PATH),
            )
            print(json.dumps(document, ensure_ascii=False, indent=2))
            return 2

        lock_file.seek(0)
        lock_file.truncate()
        lock_file.write(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "started_at": started_at,
                    "warp": args.warp,
                    "timeout": args.timeout,
                    "params": (
                        str(params_path)
                        if params_path
                        else None
                    ),
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        lock_file.flush()

        runner_command = [
            sys.executable,
            str(RUNNER),
            "--warp",
            str(args.warp),
            "--timeout",
            str(args.timeout),
        ]

        if params_path is not None:
            runner_command.extend(
                ["--params", str(params_path)]
            )

        runner_data = command_result(runner_command, args.timeout + 90)
        runner_state = extract_last_json(runner_data["stdout"])

        if runner_state is None:
            document = error_document(
                "runner did not return valid JSON",
                started_at,
                runner_returncode=runner_data["returncode"],
                runner_timed_out=runner_data["timed_out"],
                runner_stdout=runner_data["stdout"][-4000:],
                runner_stderr=runner_data["stderr"][-4000:],
            )
            write_json(LATEST_PATH, document)
            print(json.dumps(document, ensure_ascii=False, indent=2))
            return 1

        run_dir_value = runner_state.get("run_directory")
        run_dir = Path(run_dir_value).expanduser() if run_dir_value else None
        if run_dir is None or not run_dir.is_dir():
            document = error_document(
                "runner returned an invalid run directory",
                started_at,
                runner=runner_state,
            )
            write_json(LATEST_PATH, document)
            print(json.dumps(document, ensure_ascii=False, indent=2))
            return 1

        save_command_log(run_dir, "runner_command.log", runner_data)

        analyzer_command = [sys.executable, str(ANALYZER), str(run_dir)]
        analyzer_data = command_result(analyzer_command, 60)
        analysis = extract_last_json(analyzer_data["stdout"])

        result_path = run_dir / "result.json"
        if analysis is None and result_path.is_file():
            try:
                analysis = json.loads(result_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                analysis = None

        save_command_log(run_dir, "analyzer_command.log", analyzer_data)

        successful = bool(
            runner_data["returncode"] == 0
            and analysis
            and analysis.get("successful") is True
        )

        document = {
            "schema_version": 1,
            "status": "complete" if successful else "failed",
            "successful": successful,
            "started_at": started_at,
            "ended_at": now(),
            "run_id": runner_state.get("run_id"),
            "run_directory": str(run_dir),
            "candidate_name": runner_state.get("candidate_name"),
            "parameters": runner_state.get("parameters"),
            "runner_returncode": runner_data["returncode"],
            "runner_timed_out": runner_data["timed_out"],
            "analyzer_returncode": analyzer_data["returncode"],
            "analyzer_timed_out": analyzer_data["timed_out"],
            "runner": runner_state,
            "result": analysis,
            "artifacts": {
                "state": str(run_dir / "state.json"),
                "result": str(result_path),
                "telemetry": str(run_dir / "telemetry.json"),
                "experiment": str(run_dir / "experiment.json"),
                "runner_log": str(run_dir / "runner_command.log"),
                "analyzer_log": str(run_dir / "analyzer_command.log"),
                "candidate": (
                    str(run_dir / "candidate.json")
                    if (run_dir / "candidate.json").is_file()
                    else None
                ),
                "parameter_apply_log": (
                    str(run_dir / "parameter_apply.log")
                    if (run_dir / "parameter_apply.log").is_file()
                    else None
                ),
            },
            "error": None,
        }

        if analysis is None:
            document["error"] = "analyzer did not return valid JSON"
            document["analyzer_stdout"] = analyzer_data["stdout"][-4000:]
            document["analyzer_stderr"] = analyzer_data["stderr"][-4000:]
        elif not successful:
            document["error"] = (
                runner_state.get("error")
                or analysis.get("runner_error")
                or "experiment did not complete successfully"
            )

        write_json(run_dir / "experiment.json", document)
        write_json(LATEST_PATH, document)
        print(json.dumps(document, ensure_ascii=False, indent=2))
        return 0 if successful else 1


if __name__ == "__main__":
    raise SystemExit(main())
