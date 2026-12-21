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

import fcntl
import hashlib
import json
import math
import os
import re
import shlex
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(
    os.environ.get(
        "OPENCLAW_MOOS_LAB_ROOT",
        Path.home() / "openclaw-moos-lab",
    )
).expanduser().resolve()

STORE = ROOT / "dashboard/logs/chat_tools"

READ = {
    "get_status": "get_status",
    "get_guard_status": "get_guard_status",
    "autopilot_status": "autopilot_status",
    "get_mission": "get_mission",
    "list": "list_missions",
    "status": "experiment_status",
    "viewer_status": "viewer_status",
    "parameters": "get_current_parameters",
    "fleet_list": "fleet_list",
    "fleet_status": "fleet_status",
}

FIELDS = {
    "optimization_status": set(),
    "runtime_check": {"mission_id", "expected_revision"},
    "get_status": set(),
    "get_guard_status": set(),
    "autopilot_status": set(),
    "get_mission": {"mission_id"},
    "describe": set(),
    "list": set(),
    "status": set(),
    "viewer_status": set(),
    "parameters": set(),
    "create": {
        "mission_id", "waypoints", "return_point",
    },
    "select": {"mission_id"},
    "start": {
        "mission_id", "parameters", "warp", "timeout",
    },
    "run": {
        "mission_id", "waypoints", "return_point",
        "parameters", "warp", "timeout",
    },
    "viewer_start": set(),
    "fleet_list": set(),
    "fleet_status": set(),
    "fleet_get": {"fleet_dir"},
    "fleet_preview": {"plan"},
    "fleet_status_then_preview": {"plan"},
    "fleet_create": {"plan"},
    "fleet_run": {"plan", "timeout", "viewer"},
    "fleet_start": {"fleet_dir", "timeout", "viewer"},
    "fleet_stop": {"job_id"},
}


def example(request_id):
    return {
        "op": "run",
        "request_id": request_id,
        "mission_id": "triangle_demo",
        "waypoints": "0,-20:80,-20:40,-80:0,-20",
        "return_point": "0,-20",
        "parameters": {
            "survey_speed_alt": 1.2,
            "return_speed": 2.0,
        },
        "warp": 3,
        "timeout": 300,
    }


def guide(job_id):
    from moos_skill_catalog import guide as modular_guide
    return modular_guide(job_id)


def call(action, request_id=None):
    from action_router import route

    result = route({
        **action,
        "request_id": request_id or uuid.uuid4().hex,
    })

    if not isinstance(result, dict):
        raise ValueError(
            "Action Router 未回傳 JSON object"
        )

    return result


def selection(mission_id):
    from natural_language import parse_command

    parsed = parse_command(
        "切換任務 " + mission_id
    )

    request = parsed.get("action_request")

    safe = {
        "select_mission",
        "activate_mission",
        "set_active_mission",
        "switch_mission",
        "set_mission",
        "use_mission",
    }

    if (
        not parsed.get("ok")
        or parsed.get("needs_clarification")
        or not isinstance(request, dict)
        or request.get("mission_id") != mission_id
        or request.get("action") not in safe
    ):
        raise ValueError(
            "現有解析器未產生有效的任務切換操作"
        )

    return request


def validate(request):
    if not isinstance(request, dict):
        raise ValueError(
            "工具請求必須為 JSON object"
        )

    op = request.get("op", "describe")

    if op not in FIELDS:
        raise ValueError("不支援的工具操作")

    unknown = (
        set(request)
        - FIELDS[op]
        - {"op", "request_id"}
    )

    if unknown:
        raise ValueError(
            "不支援的欄位："
            + ", ".join(sorted(unknown))
        )

    if op in {"create", "select", "start", "run", "get_mission", "runtime_check"}:
        name = request.get("mission_id")

        if (
            not isinstance(name, str)
            or not re.fullmatch(
                r"[a-z][a-z0-9_]{2,47}",
                name,
            )
        ):
            raise ValueError(
                "mission_id 使用小寫英文字母開頭、"
                "數字或底線，長度 3 至 48"
            )

    if op == 'runtime_check':
        if not re.fullmatch(r'[a-f0-9]{12}', str(request.get('expected_revision', ''))):
            raise ValueError('runtime_check 必須提供12位 expected_revision')
        if not re.fullmatch(r'[A-Za-z0-9_-]{8,56}', str(request.get('request_id', ''))):
            raise ValueError('runtime_check 必須提供8～56位 request_id')
    if op == 'optimization_status' and not re.fullmatch(r'[A-Za-z0-9_-]{8,56}', str(request.get('request_id', ''))):
        raise ValueError('optimization_status 必須提供8～56位 request_id')

    if op in {"create", "run"}:
        for key, minimum, maximum in (
            ("waypoints", 2, 100),
            ("return_point", 1, 1),
        ):
            text = request.get(key)

            if (
                not isinstance(text, str)
                or len(text) > 4000
            ):
                raise ValueError(
                    key + " 必須是座標字串"
                )

            points = text.split(":")

            if not minimum <= len(points) <= maximum:
                raise ValueError(
                    key + " 的點數不正確"
                )

            for point in points:
                pair = point.split(",")

                if (
                    len(pair) != 2
                    or not all(
                        math.isfinite(float(v))
                        for v in pair
                    )
                ):
                    raise ValueError(
                        key
                        + " 必須使用有限數值的 x,y 座標"
                    )

    if op in {"start", "run"}:
        for key, default, low, high in (
            ("warp", 3, 1, 100),
            ("timeout", 300, 30, 3600),
        ):
            value = request.get(key, default)

            if (
                type(value) is not int
                or not low <= value <= high
            ):
                raise ValueError(
                    key + " 的整數範圍不正確"
                )

        parameters = request.get("parameters", {})

        if (
            not isinstance(parameters, dict)
            or any(
                type(v) not in (int, float)
                or not math.isfinite(v)
                for v in parameters.values()
            )
        ):
            raise ValueError(
                "parameters 必須為有限數值的 object"
            )

    if op == "fleet_status_then_preview":
        rid = request.get("request_id")
        if not isinstance(rid, str) or not re.fullmatch(r"[a-f0-9]{32}-[A-Za-z0-9_-]{1,12}", rid):
            raise ValueError("fleet_status_then_preview 須使用本輪 32 位 turn ID 加短後綴")
    if op in {"fleet_preview", "fleet_create", "fleet_run", "fleet_status_then_preview"}:
        from fleet_catalog import normalize
        normalize(request.get("plan"))
    if op in {"fleet_get", "fleet_start"}:
        from fleet_catalog import safe_dir
        safe_dir(request.get("fleet_dir"))
    if op in {"fleet_start", "fleet_run"}:
        value = request.get("timeout", 300)
        if type(value) is not int or not 10 <= value <= 3600:
            raise ValueError("timeout 必須是 10 至 3600 的整數")
        if type(request.get("viewer", True)) is not bool:
            raise ValueError("viewer 必須是 boolean")
    if op == "fleet_stop":
        value = request.get("job_id")
        if not isinstance(value, str) or not re.fullmatch(r"fleet_[0-9]{8}_[0-9]{6}_[a-f0-9]{8}", value):
            raise ValueError("fleet_stop 必須提供最新 fleet_status 的 job_id")
    return op


def _perform_single(request, op):
    rid = request["request_id"]
    steps = []

    def step(name, action):
        result = call(
            action,
            rid + "-" + name,
        )

        steps.append({
            "step": name,
            "response": result,
        })

        return result.get("ok") is True

    if op in {"run", "start"}:
        if not step("validate", {
            "action": "validate_parameters",
            "parameters": request.get(
                "parameters", {}
            ),
        }):
            return {
                "ok": False,
                "failed_step": "validate",
                "steps": steps,
            }

    if op in {"create", "run"}:
        action = {
            "action": "create_mission",
            **{
                key: request[key]
                for key in (
                    "mission_id",
                    "waypoints",
                    "return_point",
                )
            },
        }

        if not step("create", action):
            return {
                "ok": False,
                "failed_step": "create",
                "steps": steps,
            }

    if op in {"select", "start", "run"}:
        try:
            action = selection(
                request["mission_id"]
            )
        except Exception as exc:
            return {
                "ok": False,
                "failed_step": "select",
                "error": str(exc),
                "steps": steps,
            }

        if not step("select", action):
            return {
                "ok": False,
                "failed_step": "select",
                "steps": steps,
            }

    if op in {"start", "run"}:
        action = {
            "action": "experiment_start",
            "parameters": request.get(
                "parameters", {}
            ),
            "warp": request.get("warp", 3),
            "timeout": request.get("timeout", 300),
        }

        if not step("start", action):
            return {
                "ok": False,
                "failed_step": "start",
                "steps": steps,
            }

    if op == "viewer_start":
        if not step("viewer", {
            "action": "viewer_start",
        }):
            return {
                "ok": False,
                "failed_step": "viewer",
                "steps": steps,
            }

    return {
        "ok": True,
        "op": op,
        "mission_id": request.get("mission_id"),
        "steps": steps,
        "note": (
            "啟動成功不等於任務完成；"
            "請用 status 查詢最新結果"
        ),
    }


def perform(request, op):
    if not op.startswith("fleet_"):
        return _perform_single(request, op)
    rid = request["request_id"]
    steps = []
    def step(name, action):
        response = call(action, rid + "-" + name)
        steps.append({"step": name, "response": response})
        return response
    fleet_dir = request.get("fleet_dir")
    configuration = None
    if op in {"fleet_create", "fleet_run"}:
        response = step("create", {"action": "fleet_create", "plan": request["plan"]})
        if not response.get("ok"):
            return {"ok": False, "failed_step": "create", "steps": steps}
        configuration = response["data"]
        fleet_dir = configuration["fleet_dir"]
    if op in {"fleet_run", "fleet_start"}:
        response = step("start", {"action": "fleet_start", "fleet_dir": fleet_dir,
                                  "timeout": request.get("timeout", 300), "viewer": request.get("viewer", True)})
    elif op == "fleet_stop":
        response = step("stop", {"action": "fleet_stop", "job_id": request["job_id"]})
    else:
        response = steps[-1]["response"]
    runtime = response.get("data") or {}
    job = runtime.get("job") or {}
    return {"ok": response.get("ok") is True, "op": op, "fleet_dir": fleet_dir,
            "configuration": configuration, "job_id": job.get("job_id"),
            "status": runtime.get("status"), "active": runtime.get("active", False), "steps": steps,
            "note": "建立不代表啟動；starting/running 不代表完成，請查 fleet_status"}


def write(path, value):
    fd, name = tempfile.mkstemp(
        prefix=".receipt-",
        dir=STORE,
    )

    try:
        with os.fdopen(
            fd,
            "w",
            encoding="utf-8",
        ) as stream:
            json.dump(
                value,
                stream,
                ensure_ascii=False,
            )

        os.replace(name, path)

    finally:
        Path(name).unlink(missing_ok=True)


def _fleet_status_then_preview(request):
    """Run only the two registered read actions; the router records each independently."""
    rid = request["request_id"]
    status = call({"action": "fleet_status"}, rid + "-status")
    state = status.get("data")
    state = state if isinstance(state, dict) else {}
    job = state.get("job")
    job = job if isinstance(job, dict) else {}
    # Avoid returning historical logs and the old fleet plan to the model.
    status_step = {k: status[k] for k in
                   ("ok", "request_id", "action", "started_at", "ended_at",
                    "error", "error_code", "evidence_journal_error") if k in status}
    status_step["data"] = {k: state[k] for k in
                           ("status", "active", "checked_at") if k in state}
    status_step["data"]["job"] = {k: job[k] for k in
                                  ("job_id", "fleet_id", "status", "boat_count") if k in job}
    result = {"ok": False, "request_id": rid, "status": status_step, "preview": None}
    if status.get("ok") is not True:
        return {**result, "failed_step": "fleet_status",
                "error": status.get("error") or "查詢失敗，未呼叫預覽"}
    preview = call({"action": "fleet_preview", "plan": request["plan"]}, rid + "-preview")
    result.update(ok=preview.get("ok") is True, preview=preview)
    if not result["ok"]:
        result.update(failed_step="fleet_preview", error=preview.get("error") or "預覽失敗")
    return result


def _run_existing(request):
    op = validate(request)
    if op == 'optimization_status':
        from chat_task_guidance import optimization_status
        return optimization_status(ROOT, request)

    if op == 'runtime_check':
        from chat_single_start import runtime_check
        return runtime_check(ROOT, request)

    if op == "describe":
        return {
            "ok": True,
            "supported_ships": "configurable_fleet",
            "capabilities_revision": "fleet_chat_v1",
            "max_plan_boats": 64,
            "operations": list(FIELDS),
            "example": example(
                "由聊天室提供的本輪識別碼-run"
            ),
            "writes_through": "action_router.route",
        }

    if op == "fleet_status_then_preview":
        return _fleet_status_then_preview(request)
    if op in {"fleet_preview", "fleet_get"}:
        return call({"action": op, **{key: request[key] for key in FIELDS[op]}}, request.get("request_id"))
    if op in READ:
        response = call({
            "action": READ[op],
            **({'mission_id': request['mission_id']} if op == 'get_mission' else {}),
        }, request.get("request_id"))
        if op in {'get_status', 'get_guard_status', 'autopilot_status'}:
            from chat_single_start import compact_read
            return compact_read(response, READ[op])
        return response

    rid = request.get("request_id")

    if (
        not isinstance(rid, str)
        or not re.fullmatch(
            r"[A-Za-z0-9_-]{8,56}",
            rid,
        )
    ):
        raise ValueError(
            "修改操作必須提供長度 8 至 56 的 request_id"
        )

    STORE.mkdir(
        parents=True,
        exist_ok=True,
        mode=0o700,
    )

    digest = hashlib.sha256(
        json.dumps(
            request,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
    ).hexdigest()

    path = STORE / (rid + ".json")

    with (STORE / "tool.lock").open("a+") as lock:
        try:
            fcntl.flock(
                lock.fileno(),
                fcntl.LOCK_EX | fcntl.LOCK_NB,
            )
        except BlockingIOError:
            raise ValueError(
                "另一項聊天控制操作尚未完成"
            )

        if path.exists():
            previous = json.loads(
                path.read_text(encoding="utf-8")
            )

            if previous.get("fingerprint") != digest:
                raise ValueError(
                    "相同 request_id 不可用於不同內容"
                )

            return previous.get("result") or {
                "ok": False,
                "error": (
                    "先前操作結果未知，請先查狀態，"
                    "不可自動重跑"
                ),
            }

        receipt = {
            "fingerprint": digest,
            "result": None,
        }

        write(path, receipt)

        try:
            result = perform(request, op)
        except Exception as exc:
            result = {
                "ok": False,
                "error": str(exc),
                "note": (
                    "部分步驟可能已完成，"
                    "請先查狀態"
                ),
            }

        receipt["result"] = result
        write(path, receipt)

        return result


# CHAT_REPLY_BRIDGE_V1
def run(request):
    try:
        result = _run_existing(request)
    except Exception as exc:
        result = {"ok": False, "error": str(exc)}
    try:
        from chat_bridge import record_tool
        record_tool(request, result)
    except (OSError, ValueError, TypeError) as exc:
        result["evidence_journal_error"] = str(exc)
    return result



# MOOS_SKILLS_V1
_run_before_skill_split = run


def run(request):
    if isinstance(request, dict) and request.get('op') == 'skill_read':
        try:
            from moos_skill_catalog import read_skill
            return read_skill(request)
        except Exception as exc:
            return {'ok': False, 'op': 'skill_read', 'error': str(exc)}
    result = _run_before_skill_split(request)
    if (isinstance(request, dict) and request.get('op', 'describe') == 'describe'
            and result.get('ok')):
        from moos_skill_catalog import REVISION, metadata
        result['skills_revision'] = REVISION
        result['skills'] = metadata()
        result['operations'] = list(result.get('operations', [])) + ['skill_read']
    return result
# END_MOOS_SKILLS_V1


# CHAT_ACTION_SCOPE_V1
_run_without_chat_scope = run


def run(request):
    from chat_action_scope import enforce_tool
    try:
        enforce_tool(ROOT, request)
    except (ValueError, OSError, TypeError, KeyError) as exc:
        result = {"ok": False, "error_code": "chat_scope_denied", "error": str(exc)}
        from chat_bridge import record_tool
        record_tool(request, result)
        return result
    return _run_without_chat_scope(request)
# END_CHAT_ACTION_SCOPE_V1


if __name__ == "__main__":
    try:
        request = json.loads(
            sys.argv[1]
            if len(sys.argv) == 2
            else sys.stdin.read()
        )
        result = run(request)
    except Exception as exc:
        result = {
            "ok": False,
            "error": str(exc),
        }

    print(json.dumps(
        result,
        ensure_ascii=False,
        indent=2,
    ))

    raise SystemExit(
        0 if result.get("ok") else 1
    )
