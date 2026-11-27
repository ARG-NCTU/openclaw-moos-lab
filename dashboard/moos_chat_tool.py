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
    "list": "list_missions",
    "status": "experiment_status",
    "viewer_status": "viewer_status",
    "parameters": "get_current_parameters",
    "fleet_list": "fleet_list",
    "fleet_status": "fleet_status",
}

FIELDS = {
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
    entrance = shlex.join([sys.executable, str(ROOT / "dashboard/moos_chat_tool.py")])
    single = json.dumps(example(job_id + "-run"), ensure_ascii=False)
    fleet = {"op": "fleet_run", "request_id": job_id + "-fleet-run",
             "plan": {"fleet_id": "triangle_four", "warp": 3,
                      "triangle": {"count": 4, "origin": [0, -20], "spacing": [200, 0],
                                   "width": 80, "height": 60, "speed": 1.2, "return_speed": 2}},
             "timeout": 300, "viewer": True}
    preview = {"op": "fleet_preview", "request_id": job_id + "-fleet-preview", "plan": fleet["plan"]}
    return (
        "\n【本輪已接入的 MOOS 工具：fleet_chat_v1】\n"
        "本介面只接受最後文字追問，不使用任何 Ask User 互動提問工具。\n"
        "fleet_preview 必須帶完整 plan；預覽範例：" + json.dumps(preview, ensure_ascii=False) + "\n"
        "舊說明的『只支援單船』已過期。使用既有 exec 呼叫以下受控 JSON 入口，"
        "由 Action Router 執行；不可自行修改原始檔或另開 pAntler。\n"
        "工具入口：" + entrance + " 'JSON'；亦可把 JSON 從 stdin 傳入。\n"
        "一般聊天、詢問可不可行、假設或規劃都不代表啟動授權。"
        "明確要求開始時可直接執行；必要資訊矛盾或目標不明時才追問。\n"
        "單船 op：list / create / select / start / run / status / parameters / viewer_start / viewer_status。"
        "單船 run 的格式範例：" + single + "\n"
        "多船 op：fleet_preview 驗證並預覽不建立；fleet_create 建立版本不啟動；"
        "fleet_run 建立後啟動；fleet_list 列版本；fleet_get 讀 fleet_dir 的航線；"
        "fleet_start 啟動 fleet_dir；fleet_status 查本輪各船；fleet_stop 停止指定 job_id。\n"
        "多船範例（只示範格式，並非使用者授權）：" + json.dumps(fleet, ensure_ascii=False) + "\n"
        "plan 必須含 fleet_id，另選 triangle 或 boats。triangle 支援 count、origin[x,y]、spacing[dx,dy]、"
        "width、height、speed、return_speed、names。triangle 的已驗證範例為 80×60m、起點(0,-20)、"
        "船間平移(200,0)m；未指定幾何時可沿用這個範例並明說採用的設定。"
        "目前對話入口允許 1 至 64 艘，64 是資源檢查上限，未代表實測規模。\n"
        "自訂每船航線使用 boats:[{name,start:[x,y],waypoints:[[x,y],...],return_point:[x,y],"
        "speed,return_speed,heading,color},...]。return_point 可省略以用起點，"
        "heading/color 亦可省略；速度預設1.2、返航2m/s；warp預設3、timeout預設300實際秒。"
        "座標單位公尺。工具會分配每船連接埠，不能將多船船數放到單船 parameters。\n"
        "『先規劃、不要開始』使用 fleet_preview；『建立但先別跑』使用 fleet_create。"
        "『照剛才的開始』優先使用前文已建立版本的 fleet_dir；若只有預覽計畫，"
        "沿用同一份 plan 執行 fleet_run，不能換成範例設定。"
        "若需要更多船或修改某船航線，先 fleet_get 讀完整設定再建立新版，不能改執行快照。\n"
        "『現在進度／跑完了嗎』查 fleet_status；不要只查單船 status。"
        "停止多船前先查 fleet_status，fleet_stop 必須帶該次 job_id，"
        "工作 ID 改變會拒絕停止其他任務。不得默默用 experiment_stop 代替 fleet_stop。\n"
        "所有工具呼叫（包含預覽與查詢）都帶 request_id=" + job_id + " 加 -fleet-run/-fleet-create/-fleet-start/-fleet-stop 等後綴；"
        "同一操作重試沿用識別碼，同識別碼不得換內容。"
        "查詢使用新請求；工具 ok=false 時說明失敗，不能聲稱成功。\n"
        "啟動回傳 starting/running 不等於完成；逐船 MISSION=complete 才是完成證據。"
        "本輪初始快照早於工具操作，操作後重新查詢，以工具回執為準。"
        "Viewer 會在任務完成後保留，Viewer active 也不代表船仍航行。"
        "目前多船僅支援獨立 waypoint 航行，尚無船間避碰、協同或多船最佳化。\n"
    )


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

    if op in {"create", "select", "start", "run"}:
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

    if op in {"fleet_preview", "fleet_create", "fleet_run"}:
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


def _run_existing(request):
    op = validate(request)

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

    if op in {"fleet_preview", "fleet_get"}:
        return call({"action": op, **{key: request[key] for key in FIELDS[op]}})
    if op in READ:
        return call({
            "action": READ[op],
        })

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
