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
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path


LAB_ROOT = Path(
    os.environ.get(
        "OPENCLAW_MOOS_LAB_ROOT",
        Path.home() / "openclaw-moos-lab",
    )
).expanduser()

DASHBOARD_DIR = LAB_ROOT / "dashboard"
LOG_DIR = DASHBOARD_DIR / "logs"
REQUEST_DIR = LOG_DIR / "requests"

MOOS_LAB = LAB_ROOT / "bin" / "moos-lab"
POLICY_PATH = LAB_ROOT / "config" / "parameter_policy.json"

EXPERIMENT_SERVICE = (
    DASHBOARD_DIR / "experiment_service.py"
)
VIEWER_SERVICE = (
    DASHBOARD_DIR / "viewer_service.py"
)
CANDIDATE_DIR = DASHBOARD_DIR / "candidates"

ACTION_LOCK_PATH = LOG_DIR / "action_router.lock"
AUDIT_LOG_PATH = LOG_DIR / "action_audit.jsonl"

REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,80}$")


SIMPLE_ACTIONS = {
    "get_status": {
        "moos_action": "status",
        "mutating": False,
    },
    "get_best": {
        "moos_action": "best",
        "mutating": False,
    },
    "get_guard_status": {
        "moos_action": "guard-status",
        "mutating": False,
    },
    "optimizer_pause": {
        "moos_action": "pause",
        "mutating": True,
    },
    "optimizer_stop": {
        "moos_action": "stop",
        "mutating": True,
    },
    "autopilot_status": {
        "moos_action": "autopilot-status",
        "mutating": False,
    },
    "autopilot_pause": {
        "moos_action": "autopilot-pause",
        "mutating": True,
    },
    "autopilot_resume": {
        "moos_action": "autopilot-resume",
        "mutating": True,
    },
    "autopilot_stop": {
        "moos_action": "autopilot-stop",
        "mutating": True,
    },
    "recover": {
        "moos_action": "recover",
        "mutating": True,
    },
    "emergency_stop": {
        "moos_action": "emergency-stop",
        "mutating": True,
    },
}


def now():
    return dt.datetime.now().astimezone().isoformat(
        timespec="seconds"
    )


def read_json(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"找不到檔案：{path}")
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 格式錯誤：{path}") from exc

    if not isinstance(value, dict):
        raise ValueError(f"JSON 根節點必須是 object：{path}")

    return value


def write_json_atomic(path, value):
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


def append_audit(record):
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    with AUDIT_LOG_PATH.open(
        "a",
        encoding="utf-8",
    ) as stream:
        stream.write(
            json.dumps(
                record,
                ensure_ascii=False,
                separators=(",", ":"),
            )
            + "\n"
        )
        stream.flush()


def normalize_request_id(value):
    if value is None:
        return uuid.uuid4().hex

    if not isinstance(value, str):
        raise ValueError("request_id 必須是字串")

    if not REQUEST_ID_PATTERN.fullmatch(value):
        raise ValueError(
            "request_id 只能包含英文字母、數字、"
            "底線或連字號，長度必須為 8 到 80"
        )

    return value


def require_integer(
    request,
    name,
    default,
    minimum,
    maximum,
):
    value = request.get(name, default)

    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} 必須是整數")

    if value < minimum or value > maximum:
        raise ValueError(
            f"{name} 必須介於 {minimum} 和 {maximum}"
        )

    return value


def load_parameter_specifications():
    policy = read_json(POLICY_PATH)
    specifications = policy.get("parameters")

    if not isinstance(specifications, dict):
        raise ValueError(
            "parameter_policy.json 缺少 parameters"
        )

    return specifications


def parameter_defaults():
    specifications = load_parameter_specifications()

    return {
        name: float(specification["default"])
        for name, specification in specifications.items()
    }


def validate_parameter_values(
    parameters,
    baseline=None,
    require_all=False,
):
    if not isinstance(parameters, dict):
        raise ValueError("parameters 必須是 JSON object")

    specifications = load_parameter_specifications()
    allowed = set(specifications)
    provided_names = set(parameters)

    unknown = sorted(provided_names - allowed)

    if unknown:
        raise ValueError(
            "不允許的參數：" + ", ".join(unknown)
        )

    if require_all:
        missing = sorted(allowed - provided_names)

        if missing:
            raise ValueError(
                "缺少必要參數：" + ", ".join(missing)
            )

    if baseline is None:
        baseline = parameter_defaults()

    if not isinstance(baseline, dict):
        raise ValueError("baseline 必須是 JSON object")

    effective = {}

    for name, specification in specifications.items():
        value = baseline.get(
            name,
            specification["default"],
        )

        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
        ):
            raise ValueError(
                f"baseline 的 {name} 必須是數字"
            )

        number = float(value)
        minimum = float(specification["minimum"])
        maximum = float(specification["maximum"])

        if number < minimum or number > maximum:
            raise ValueError(
                f"baseline 的 {name} 必須介於 "
                f"{minimum} 和 {maximum}"
            )

        effective[name] = number

    validated = {}

    for name, value in parameters.items():
        specification = specifications[name]

        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
        ):
            raise ValueError(f"{name} 必須是數字")

        number = float(value)
        minimum = float(specification["minimum"])
        maximum = float(specification["maximum"])

        if number < minimum or number > maximum:
            raise ValueError(
                f"{name} 必須介於 "
                f"{minimum} 和 {maximum}"
            )

        validated[name] = number
        effective[name] = number

    if (
        effective["survey_slip_radius"]
        < effective["survey_capture_radius"]
    ):
        raise ValueError(
            "survey_slip_radius 不可小於 "
            "survey_capture_radius"
        )

    return {
        "provided": validated,
        "effective": effective,
    }


def get_current_parameters():
    # MISSION_PARAMETERS_V1
    import mission_service
    scoped = mission_service.baseline(
        sys.modules[__name__]
    )
    if scoped is not None:
        return scoped
    defaults = parameter_defaults()

    best_result = run_moos_command(
        [
            str(MOOS_LAB),
            "best",
        ]
    )

    if best_result.get("ok"):
        best = best_result.get("data", {})
        parameters = best.get("parameters")

        if (
            best.get("status") == "confirmed"
            and isinstance(parameters, dict)
        ):
            try:
                validation = validate_parameter_values(
                    parameters,
                    baseline=defaults,
                    require_all=True,
                )
            except ValueError:
                pass
            else:
                return {
                    "source": "confirmed_best",
                    "status": "confirmed",
                    "parameter_signature": best.get(
                        "parameter_signature"
                    ),
                    "candidate_names": best.get(
                        "candidate_names",
                        [],
                    ),
                    "parameters": validation["effective"],
                }

    return {
        "source": "policy_defaults",
        "status": "fallback",
        "parameter_signature": None,
        "candidate_names": [],
        "parameters": defaults,
        "warning": (
            "找不到可用的 confirmed best，"
            "目前使用 policy defaults"
        ),
    }


def _prepare_candidate_before_missions(parameters):
    current = get_current_parameters()

    validation = validate_parameter_values(
        parameters,
        baseline=current["parameters"],
    )

    effective = validation["effective"]

    canonical = json.dumps(
        effective,
        sort_keys=True,
        separators=(",", ":"),
    )

    signature = hashlib.sha256(
        canonical.encode("utf-8")
    ).hexdigest()[:12]

    timestamp = dt.datetime.now().strftime(
        "%Y%m%d_%H%M%S_%f"
    )

    candidate_name = (
        f"dashboard_{timestamp}_{signature}"
    )

    candidate = {
        "schema_version": 1,
        "name": candidate_name,
        "generated_at": now(),
        "generator": "dashboard_manual_v1",
        "parent_signature": current.get(
            "parameter_signature"
        ),
        "parameter_signature": signature,
        "parameters": effective,
    }

    candidate_path = (
        CANDIDATE_DIR / f"{candidate_name}.json"
    )

    write_json_atomic(
        candidate_path,
        candidate,
    )

    return {
        "candidate_path": str(candidate_path),
        "candidate": candidate,
        "baseline_source": current["source"],
        "provided": validation["provided"],
        "effective": effective,
    }


def prepare_candidate(parameters):
    import mission_service
    return mission_service.attach(
        _prepare_candidate_before_missions(parameters),
        sys.modules[__name__],
    )


def build_command(request):
    action = request.get("action")

    if not isinstance(action, str):
        raise ValueError("action 必須是字串")

    if action in SIMPLE_ACTIONS:
        definition = SIMPLE_ACTIONS[action]

        if action == "emergency_stop":
            if (
                request.get("confirmation")
                != "EMERGENCY_STOP"
            ):
                raise ValueError(
                    "Emergency Stop 必須提供 "
                    'confirmation="EMERGENCY_STOP"'
                )

        return (
            [
                str(MOOS_LAB),
                definition["moos_action"],
            ],
            definition["mutating"],
        )

    if action in {
        "optimizer_start",
        "optimizer_resume",
    }:
        max_candidates = require_integer(
            request,
            "max_candidates",
            5,
            1,
            50,
        )
        warp = require_integer(
            request,
            "warp",
            10,
            1,
            100,
        )
        timeout = require_integer(
            request,
            "timeout",
            180,
            10,
            3600,
        )

        moos_action = (
            "optimize-start"
            if action == "optimizer_start"
            else "resume"
        )

        return (
            [
                str(MOOS_LAB),
                moos_action,
                "--max-candidates",
                str(max_candidates),
                "--warp",
                str(warp),
                "--timeout",
                str(timeout),
            ],
            True,
        )

    if action == "autopilot_start":
        max_cycles = require_integer(
            request,
            "max_cycles",
            10,
            1,
            10,
        )

        return (
            [
                str(MOOS_LAB),
                "autopilot-start",
                "--max-cycles",
                str(max_cycles),
            ],
            True,
        )

    raise ValueError(f"不支援的 action：{action}")


def run_moos_command(command):
    if not MOOS_LAB.is_file():
        raise ValueError(
            f"找不到受控入口：{MOOS_LAB}"
        )

    try:
        completed = subprocess.run(
            command,
            cwd=LAB_ROOT,
            text=True,
            capture_output=True,
            timeout=35,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("動作執行逾時") from exc

    stdout = completed.stdout or ""
    stderr = completed.stderr or ""

    try:
        document = json.loads(stdout)
    except json.JSONDecodeError:
        document = None

    if not isinstance(document, dict):
        return {
            "ok": False,
            "returncode": completed.returncode,
            "error": "moos-lab 未回傳有效 JSON",
            "stdout": stdout[-2000:],
            "stderr": stderr[-2000:],
        }

    return {
        "ok": completed.returncode == 0,
        "returncode": completed.returncode,
        "data": document,
        "stderr": stderr[-2000:] if stderr else "",
    }


def run_experiment_service(arguments):
    if not EXPERIMENT_SERVICE.is_file():
        raise ValueError(
            f"找不到實驗服務：{EXPERIMENT_SERVICE}"
        )

    command = [
        sys.executable,
        str(EXPERIMENT_SERVICE),
        *arguments,
    ]

    try:
        completed = subprocess.run(
            command,
            cwd=LAB_ROOT,
            text=True,
            capture_output=True,
            timeout=40,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("實驗服務動作逾時") from exc

    stdout = completed.stdout or ""
    stderr = completed.stderr or ""

    try:
        document = json.loads(stdout)
    except json.JSONDecodeError:
        document = None

    if not isinstance(document, dict):
        return {
            "ok": False,
            "returncode": completed.returncode,
            "error": "實驗服務未回傳有效 JSON",
            "stdout": stdout[-2000:],
            "stderr": stderr[-2000:],
        }

    return {
        "ok": (
            completed.returncode == 0
            and document.get("ok", True) is True
        ),
        "returncode": completed.returncode,
        "data": document,
        "stderr": stderr[-2000:] if stderr else "",
    }


@contextlib.contextmanager
def action_lock(enabled):
    if not enabled:
        yield
        return

    LOG_DIR.mkdir(parents=True, exist_ok=True)

    with ACTION_LOCK_PATH.open(
        "a+",
        encoding="utf-8",
    ) as lock_file:
        try:
            fcntl.flock(
                lock_file.fileno(),
                fcntl.LOCK_EX | fcntl.LOCK_NB,
            )
        except BlockingIOError as exc:
            raise ValueError(
                "另一個控制動作正在執行，請稍後再試"
            ) from exc

        try:
            yield
        finally:
            fcntl.flock(
                lock_file.fileno(),
                fcntl.LOCK_UN,
            )

# VIEWER_LIFECYCLE_V1

def wait_for_local_port(port, timeout):
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        try:
            with socket.socket(
                socket.AF_INET,
                socket.SOCK_STREAM,
            ) as connection:
                connection.settimeout(0.3)

                if (
                    connection.connect_ex(
                        ("127.0.0.1", port)
                    )
                    == 0
                ):
                    return True
        except OSError:
            pass

        time.sleep(0.2)

    return False


def run_viewer_service(arguments):
    # Select the active fleet's shore; otherwise use the single-boat template.
    if arguments and arguments[0] == "start" and "--mission" not in arguments:
        import fleet_service
        fleet = fleet_service.status()
        mission = ((fleet.get("job") or {}).get("shoreside_mission") if fleet.get("active")
                   else str(LAB_ROOT / "missions/s1_alpha_headless/alpha.moos"))
        arguments = [*arguments, "--mission", mission]
    if not VIEWER_SERVICE.is_file():
        raise ValueError(
            f"找不到 Viewer 服務：{VIEWER_SERVICE}"
        )

    command = [
        sys.executable,
        str(VIEWER_SERVICE),
        *arguments,
    ]

    try:
        completed = subprocess.run(
            command,
            cwd=LAB_ROOT,
            text=True,
            capture_output=True,
            timeout=40,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(
            "Viewer 服務動作逾時"
        ) from exc

    stdout = completed.stdout or ""
    stderr = completed.stderr or ""

    try:
        document = json.loads(stdout)
    except json.JSONDecodeError:
        document = None

    if not isinstance(document, dict):
        return {
            "ok": False,
            "returncode": completed.returncode,
            "error": "Viewer 服務未回傳有效 JSON",
            "stdout": stdout[-2000:],
            "stderr": stderr[-2000:],
        }

    return {
        "ok": completed.returncode == 0,
        "returncode": completed.returncode,
        "data": document,
        "stderr": stderr[-2000:] if stderr else "",
    }

# LOG_QUERY_ROUTER_V1
def run_log_query_service(request):
    service = DASHBOARD_DIR / "log_query_service.py"
    if not service.is_file():
        raise ValueError("找不到日誌查詢服務")
    try:
        completed = subprocess.run(
            [
                sys.executable,
                str(service),
                json.dumps(request, ensure_ascii=False, allow_nan=False),
            ],
            cwd=LAB_ROOT,
            text=True,
            capture_output=True,
            timeout=15,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("日誌查詢逾時") from exc

    try:
        document = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise ValueError("日誌查詢服務未回傳有效 JSON") from exc

    if not isinstance(document, dict):
        raise ValueError("日誌查詢服務回傳格式不符")

    if completed.returncode != 0:
        document["ok"] = False

    return document


def route(request):
    started_at = now()
    request_id = None
    action = None

    try:
        if not isinstance(request, dict):
            raise ValueError("請求必須是 JSON object")

        request_id = normalize_request_id(
            request.get("request_id")
        )
        action = request.get("action")

        REQUEST_DIR.mkdir(
            parents=True,
            exist_ok=True,
        )

        receipt_path = REQUEST_DIR / (
            request_id + ".json"
        )

        if receipt_path.is_file():
            previous = read_json(receipt_path)
            previous["duplicate"] = True
            return previous

        # FLEET_CHAT_V1
        if action in {"fleet_preview", "fleet_create", "fleet_list", "fleet_get"}:
            import fleet_catalog
            with action_lock(action == "fleet_create"):
                response = fleet_catalog.handle(request)
            result = {"ok": response.get("ok") is True, "data": response.get("data"),
                      "request_id": request_id, "action": action, "started_at": started_at, "ended_at": now()}
            write_json_atomic(receipt_path, result)
            append_audit({"timestamp": now(), "request_id": request_id, "action": action,
                          "ok": result["ok"], "fleet_id": (response.get("data") or {}).get("fleet_id")})
            return result

        # FLEET_RUNTIME_V1
        if action in {"fleet_start", "fleet_status", "fleet_stop"}:
            import fleet_service
            with action_lock(action != "fleet_status"):
                if action == "fleet_start":
                    fleet_dir = request.get("fleet_dir")
                    if not isinstance(fleet_dir, str) or not fleet_dir:
                        raise ValueError("fleet_dir 必須是已產生的多船任務資料夾")
                    fleet_path = Path(fleet_dir).expanduser()
                    if not fleet_path.is_absolute():
                        fleet_path = LAB_ROOT / fleet_path
                    response = fleet_service.start(fleet_path, request.get("timeout", 300),
                                                   request.get("viewer", True), request_id)
                elif action == "fleet_stop":
                    response = fleet_service.stop(request.get("job_id"))
                else:
                    response = fleet_service.status()
            result = {"ok": response.get("ok") is True, "request_id": request_id,
                      "action": action, "started_at": started_at, "ended_at": now(), "data": response}
            write_json_atomic(receipt_path, result)
            append_audit({"timestamp": now(), "request_id": request_id, "action": action,
                          "ok": result["ok"], "job_id": (response.get("job") or {}).get("job_id")})
            return result

        # MISSION_ROUTER_V1
        import mission_service
        with action_lock(action in {
            "create_mission",
            "select_mission",
            "analyze_experiment_logs",
        }):
            response = mission_service.handle(
                request,
                sys.modules[__name__],
            )

        if response is not None:
            result = dict(
                response,
                request_id=request_id,
                action=action,
                started_at=started_at,
                ended_at=now(),
            )

            write_json_atomic(
                receipt_path,
                result,
            )

            append_audit({
                "timestamp": now(),
                "request_id": request_id,
                "action": action,
                "ok": result["ok"],
                "mission_id":
                    mission_service.selected(),
            })

            return result

        # LOG_QUERY_ROUTE_BRANCH_V1
        if isinstance(action, str) and action in {
            "get_log_datasets", "get_log_summary",
            "get_log_quality", "get_log_contacts",
        }:
            response = run_log_query_service(request)

            result = {
                "ok": response.get("ok") is True,
                "request_id": request_id,
                "action": action,
                "started_at": started_at,
                "ended_at": now(),
            }

            if result["ok"]:
                result["data"] = response.get("data")
            else:
                result["error"] = response.get(
                    "error", "日誌查詢失敗"
                )

            write_json_atomic(receipt_path, result)

            append_audit({
                "timestamp": now(),
                "request_id": request_id,
                "action": action,
                "ok": result["ok"],
                "dataset": request.get("dataset"),
                "community": request.get("community"),
                "contact": request.get("contact"),
            })

            return result

        if action == "get_parameter_policy":
            result = {
                "ok": True,
                "request_id": request_id,
                "action": action,
                "started_at": started_at,
                "ended_at": now(),
                "data": read_json(POLICY_PATH),
            }

            write_json_atomic(
                receipt_path,
                result,
            )

            append_audit(
                {
                    "timestamp": now(),
                    "request_id": request_id,
                    "action": action,
                    "ok": True,
                }
            )

            return result

        if action == "validate_parameters":
            current = get_current_parameters()

            validation = validate_parameter_values(
                request.get("parameters"),
                baseline=current["parameters"],
            )

            validation["baseline_source"] = (
                current["source"]
            )

            result = {
                "ok": True,
                "request_id": request_id,
                "action": action,
                "started_at": started_at,
                "ended_at": now(),
                "data": validation,
            }

            write_json_atomic(
                receipt_path,
                result,
            )

            append_audit(
                {
                    "timestamp": now(),
                    "request_id": request_id,
                    "action": action,
                    "ok": True,
                    "parameters": validation["provided"],
                }
            )

            return result

        if action == "get_current_parameters":
            current = get_current_parameters()

            result = {
                "ok": True,
                "request_id": request_id,
                "action": action,
                "started_at": started_at,
                "ended_at": now(),
                "data": current,
            }

            write_json_atomic(receipt_path, result)

            append_audit(
                {
                    "timestamp": now(),
                    "request_id": request_id,
                    "action": action,
                    "ok": True,
                    "source": current["source"],
                }
            )

            return result

        if action == "prepare_parameters":
            with action_lock(True):
                prepared = prepare_candidate(
                    request.get("parameters", {})
                )

            result = {
                "ok": True,
                "request_id": request_id,
                "action": action,
                "started_at": started_at,
                "ended_at": now(),
                "data": prepared,
            }

            write_json_atomic(receipt_path, result)

            append_audit(
                {
                    "timestamp": now(),
                    "request_id": request_id,
                    "action": action,
                    "ok": True,
                    "candidate_path": prepared[
                        "candidate_path"
                    ],
                    "parameters": prepared["effective"],
                }
            )

            return result

        if action in {
            "viewer_status",
            "viewer_start",
            "viewer_restart",
            "viewer_stop",
        }:
            mutating = action != "viewer_status"

            with action_lock(mutating):
                if action == "viewer_status":
                    service_result = run_viewer_service(
                        ["status"]
                    )

                elif action == "viewer_stop":
                    service_result = run_viewer_service(
                        ["stop"]
                    )

                else:
                    experiment_result = (
                        run_experiment_service(
                            ["status"]
                        )
                    )

                    experiment_data = (
                        experiment_result.get("data")
                    )

                    if action == "viewer_restart":
                        stop_result = (
                            run_viewer_service(
                                ["stop"]
                            )
                        )

                        if not stop_result.get("ok"):
                            raise ValueError(
                                "無法停止既有 Viewer"
                            )

                    service_result = run_viewer_service(
                        ["start"]
                    )

            result = {
                "ok": service_result["ok"],
                "request_id": request_id,
                "action": action,
                "started_at": started_at,
                "ended_at": now(),
                "result": {
                    "service": service_result,
                },
            }

            write_json_atomic(
                receipt_path,
                result,
            )

            append_audit(
                {
                    "timestamp": now(),
                    "request_id": request_id,
                    "action": action,
                    "ok": result["ok"],
                    "returncode": (
                        service_result.get(
                            "returncode"
                        )
                    ),
                }
            )

            return result

        if action in {
            "experiment_start",
            "repeat_start",
            "experiment_status",
            "experiment_stop",
        }:
            mutating = action != "experiment_status"
            prepared = None
            viewer_result = None

            with action_lock(mutating):
                if action == "experiment_status":
                    service_result = (
                        run_experiment_service(
                            ["status"]
                        )
                    )

                elif action == "experiment_stop":
                    viewer_result = run_viewer_service(
                        ["stop"]
                    )

                    service_result = (
                        run_experiment_service(
                            ["stop"]
                        )
                    )

                else:
                    # PERSISTENT_VIEWER_LIFECYCLE_V1
                    viewer_result = run_viewer_service(
                        ["start"]
                    )

                    warp = require_integer(
                        request,
                        "warp",
                        10,
                        1,
                        100,
                    )
                    timeout = require_integer(
                        request,
                        "timeout",
                        180,
                        30,
                        3600,
                    )

                    prepared = prepare_candidate(
                        request.get("parameters", {})
                    )

                    arguments = [
                        "start",
                        "--mode",
                        (
                            "single"
                            if action
                            == "experiment_start"
                            else "repeat"
                        ),
                        "--candidate",
                        prepared["candidate_path"],
                        "--warp",
                        str(warp),
                        "--timeout",
                        str(timeout),
                    ]

                    if action == "repeat_start":
                        repeats = require_integer(
                            request,
                            "repeats",
                            3,
                            1,
                            20,
                        )
                        max_failures = require_integer(
                            request,
                            "max_failures",
                            2,
                            1,
                            10,
                        )
                        min_repeats = require_integer(
                            request,
                            "min_repeats",
                            min(3, repeats),
                            1,
                            repeats,
                        )

                        arguments.extend(
                            [
                                "--repeats",
                                str(repeats),
                                "--max-failures",
                                str(max_failures),
                                "--min-repeats",
                                str(min_repeats),
                            ]
                        )

                    service_result = (
                        run_experiment_service(
                            arguments
                        )
                    )

                    if (
                        action in {
                            "experiment_start",
                            "repeat_start",
                        }
                        and service_result.get("ok")
                    ):
                        if wait_for_local_port(
                            9100,
                            15,
                        ):
                            viewer_result = (
                                run_viewer_service(
                                    ["start"]
                                )
                            )
                        else:
                            viewer_result = {
                                "ok": False,
                                "returncode": None,
                                "error": (
                                    "MOOSDB port 9100 "
                                    "未在 15 秒內上線"
                                ),
                            }

            operation = {
                "service": service_result,
            }

            if prepared is not None:
                operation["prepared"] = prepared

            if viewer_result is not None:
                operation["viewer"] = viewer_result

            result = {
                "ok": service_result["ok"],
                "request_id": request_id,
                "action": action,
                "started_at": started_at,
                "ended_at": now(),
                "result": operation,
            }

            write_json_atomic(receipt_path, result)

            audit_record = {
                "timestamp": now(),
                "request_id": request_id,
                "action": action,
                "ok": result["ok"],
                "returncode": service_result.get(
                    "returncode"
                ),
            }

            if prepared is not None:
                audit_record["candidate_path"] = (
                    prepared["candidate_path"]
                )
                audit_record["parameters"] = (
                    prepared["effective"]
                )

            append_audit(audit_record)

            return result

        command, mutating = build_command(request)

        with action_lock(mutating):
            if action in {
                "optimizer_start",
                "optimizer_resume",
                "autopilot_start",
                "autopilot_resume",
            }:
                run_viewer_service(
                    ["start"]
                )

            command_result = run_moos_command(command)

        result = {
            "ok": command_result["ok"],
            "request_id": request_id,
            "action": action,
            "started_at": started_at,
            "ended_at": now(),
            "result": command_result,
        }

        write_json_atomic(
            receipt_path,
            result,
        )

        append_audit(
            {
                "timestamp": now(),
                "request_id": request_id,
                "action": action,
                "ok": result["ok"],
                "returncode": command_result.get(
                    "returncode"
                ),
            }
        )

        return result

    except (ValueError, OSError) as exc:
        result = {
            "ok": False,
            "request_id": request_id,
            "action": action,
            "started_at": started_at,
            "ended_at": now(),
            "error": str(exc),
        }

        append_audit(
            {
                "timestamp": now(),
                "request_id": request_id,
                "action": action,
                "ok": False,
                "error": str(exc),
            }
        )

        return result


def main():
    parser = argparse.ArgumentParser(
        description="Safe Dashboard action router"
    )
    parser.add_argument(
        "request",
        help="JSON request object",
    )
    args = parser.parse_args()

    try:
        request = json.loads(args.request)
    except json.JSONDecodeError as exc:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": (
                        "request 不是有效 JSON："
                        + str(exc)
                    ),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    result = route(request)

    print(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
        )
    )

    return 0 if result.get("ok") else 1


# CHAT_ACTION_SCOPE_V1
_route_without_chat_scope = route


def route(request):
    from chat_action_scope import enforce_action, check_create_preflight
    try:
        enforce_action(LAB_ROOT, request)
        check_create_preflight(LAB_ROOT, request)
    except (ValueError, OSError, TypeError, KeyError) as exc:
        result = {"ok": False, "error_code": "chat_scope_denied", "error": str(exc),
                  "action": request.get("action") if isinstance(request, dict) else None,
                  "request_id": request.get("request_id") if isinstance(request, dict) else None,
                  "started_at": now(), "ended_at": now()}
        append_audit({"timestamp": now(), "request_id": result["request_id"],
                      "action": result["action"], "ok": False, "blocked": True,
                      "error_code": "chat_scope_denied", "error": str(exc)})
    else:
        result = _route_without_chat_scope(request)
    try:
        from chat_bridge import record_tool
        if isinstance(request, dict):
            record_tool({**request, "op": request.get("action")}, result)
    except (OSError, ValueError, TypeError) as exc:
        result["evidence_journal_error"] = str(exc)
    return result
# END_CHAT_ACTION_SCOPE_V1


if __name__ == "__main__":
    raise SystemExit(main())
