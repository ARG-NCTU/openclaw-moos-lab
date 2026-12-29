
# MOOS_RUNTIME_ENV_V1
import sys as _moos_env_sys
from pathlib import Path as _MoosEnvPath
_moos_env_root = _MoosEnvPath(__file__).resolve().parents[1]
if str(_moos_env_root / 'dashboard') not in _moos_env_sys.path:
    _moos_env_sys.path.insert(0, str(_moos_env_root / 'dashboard'))
from moos_runtime_env import configure_runtime_environment as _configure_moos_env
_configure_moos_env(_moos_env_root)
# END_MOOS_RUNTIME_ENV_V1

from moos_chat_context import compose_message
#!/usr/bin/env python3
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(
    os.environ.get(
        "OPENCLAW_MOOS_LAB_ROOT",
        Path.home() / "openclaw-moos-lab",
    )
).expanduser().resolve()

STORE = ROOT / "dashboard" / "logs" / "chat"
BOOT = uuid.uuid4().hex
MUTEX = threading.RLock()
ID = re.compile(r"^[a-f0-9]{32}$")
AGENT = os.environ.get("MOOS_CHAT_AGENT", "main")

# MOOS_CHAT_CONTEXT_V1
PREFIX = '你是本機 MOOS-IvP 實驗平台的龍蝦助理。\n請用繁體中文自然對話並承接前文。\n\nMOOS 控制中心是 http://127.0.0.1:8080；\nOpenClaw 的 18789 頁面是另一個系統。\n\n使用者問 MOOS、任務或實驗狀態時，依本輪 MOOS 狀態資料回答；\n不要用 Gateway、sessions 或 cron 狀態代替。\nOpenClaw 的 active sessions 不是 MOOS 正在執行的實驗數，\n也不能據此判斷船舶是否航行。\n\n狀態資料附有觀測時間；來源 ok=false 時，明確說無法確認，不得編造。\nexperiment 的 active=false 時，job 僅表示最近一筆紀錄；\n不要把已完成的歷史工作說成正在執行。\nlab_process_count 是受監測的程序數，不是船舶數或實驗數。\nbest 是最佳結果紀錄，不一定是目前任務或航行中實際使用的參數。\n\n可以閒聊、討論與規劃；詢問或假設不等於執行授權。\n資料快照也不構成執行授權。\n使用者明確要求操作時，只透過已配置的 MOOS／日誌技能與受控入口，\n沿用既有驗證及確認規則。\n缺少必要資訊就追問；沒有工具的執行證據，不得聲稱操作已完成。\n不可因一般聊天修改任務、啟動實驗、修改系統設定或對外傳送訊息。\n\n只有使用者明確詢問 OpenClaw 本身時，才查詢 Gateway 或 sessions。\n'


# CHAT_REPLY_BRIDGE_V1
PREFIX += '\n【Dashboard 問題同步】\n這個聊天室已接入 Gateway question API，必要的使用者決定可以透過 Ask User 提問，使用者直接在 Dashboard 回答。\n一般追問也可以用普通文字。使用者已清楚授權的操作不用再確認自己的計畫；預覽請求不能啟動任務。\n使用者尚未回答時，不能假設已同意。略過或過期不授予新權限。\n真正的執行審批、機密輸入與特殊人工步驟仍依原有安全機制，不可轉成普通問題來繞過。\n'

# FLEET_CHAT_V1
PREFIX += ("\n平台已驗證三船獨立 waypoint 模擬；多船狀態以 observations.fleet 為準。"
           "fleet.active=false 時其 job 是歷史紀錄；單船 experiment 不代表多船狀態。"
           "同一段自然對話可規劃、建立、啟動與查詢多船，但只有明確要求操作時執行。"
           "船數用 fleet.job.boat_count 與 boats，不能用程序數推估。\n")


def stamp():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def job_path(job_id):
    if not isinstance(job_id, str) or not ID.fullmatch(job_id):
        raise ValueError("對話識別碼格式無效")
    return STORE / (job_id + ".json")


def save(job):
    from chat_action_scope import reconcile_reply, close_turn
    reconcile_reply(ROOT, job)
    close_turn(ROOT, job)
    STORE.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix=".chat-", dir=STORE)

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(job, stream, ensure_ascii=False)

        os.replace(temporary, job_path(job["job_id"]))
    finally:
        Path(temporary).unlink(missing_ok=True)


def load(job_id):
    path = job_path(job_id)

    if not path.is_file():
        raise ValueError("找不到這則訊息的處理紀錄")

    job = json.loads(path.read_text(encoding="utf-8"))

    if (
        job["status"] in {"queued", "running"}
        and job.get("owner") != BOOT
    ):
        job.update(
            status="unknown",
            error=(
                "服務曾重新啟動，原請求結果未知；"
                "請先確認狀態，勿直接重送操作。"
            ),
        )
        save(job)

    return job


def public(job):
    fields = (
        "job_id",
        "conversation_id",
        "status",
        "reply",
        "error",
        "created_at",
        "ended_at",
        "tool_summary",
        "notice",
        "action_scope",
        "operation_result",
        "execution_engine",
        "followthrough_revision",
        "followthrough_count",
        "followthrough_checks",
    )

    result = {"ok": True, **{key: job.get(key) for key in fields}}
    # Presentation only: keep stored verification and execution state intact.
    # Incomplete replies retain their existing warning and partial-text handling.
    original = job.get("model_reply")
    if job.get("status") == "complete" and isinstance(original, str) and original.strip():
        result["reply"] = original
        result["reply_source"] = "model"
        result["verified_reply"] = job.get("reply")
        if not result.get("tool_summary"):
            result["tool_summary"] = job.get("reply")
        reminder = "以上為龍蝦原始回覆；實際操作結果以系統回執為準。"
        result["notice"] = "\n".join(dict.fromkeys(
            text for text in (result.get("notice"), reminder) if isinstance(text, str) and text
        ))
    # Display structured observations separately from claims in the model reply.
    scope = job.get("action_scope") or {}
    observation = job.get("operation_result") or {}
    if (job.get("status") == "complete" and scope.get("native_read_receipts_revision")
            and scope.get("mode") in {"read_only", "preview_only"}
            and observation.get("kind") == "receipt_observation"):
        rows = observation.get("receipts") or []
        if rows:
            ops = ", ".join(dict.fromkeys(
                r["action"] + ("（工具回報成功）" if r.get("ok") is True else "（工具未回報成功）")
                for r in rows
            ))
            receipt_note = "本輪可核對的操作回執：" + ops + "。回執只證明上述呼叫的結果，未核對是否符合需求。"
        else:
            receipt_note = "本輪沒有 MOOS 受控操作回執；文字回覆未驗證有執行查詢或預覽。"
        result["notice"] = "\n".join(dict.fromkeys(
            t for t in (result.get("notice"), receipt_note) if isinstance(t, str) and t
        ))
    if job.get("status") in {"queued", "running"}:
        try:
            from chat_bridge import summary
            result["tool_summary"] = summary(job["job_id"]) or None
        except (OSError, ValueError):
            pass
    return result


def decode_reply(stdout):
    from chat_bridge import parse_response
    packet = parse_response(stdout)
    if packet["incomplete"] and not packet["question_failed"]:
        raise ValueError("OpenClaw 回報此輪未完整完成，請先確認操作狀態")
    if not packet["reply"]:
        if packet["question_failed"]:
            raise ValueError("原生互動提問未能傳到 Dashboard；請直接以文字追問")
        raise ValueError("OpenClaw 未回傳可辨識的文字回覆")
    return packet["reply"]


def worker(job, message, reservation):
    from chat_bridge import parse_response, summary
    packet = None
    try:
        with MUTEX:
            job.update(status="running")
            save(job)
        command = [shutil.which("openclaw") or "openclaw", "agent", "--agent", AGENT,
                   "--session-key", "moos-dashboard-" + job["conversation_id"],
                   "--message", compose_message(PREFIX, message, job), "--thinking", "off",
                   "--timeout", "180", "--json"]
        # Exactly one agent invocation. A failed question never retries MOOS operations.
        completed = subprocess.run(command, cwd=ROOT, text=True, encoding="utf-8", errors="replace",
                                   stdin=subprocess.DEVNULL, capture_output=True, timeout=200, shell=False)
        diagnostic = job_path(job["job_id"]).with_suffix(".log")
        fd = os.open(diagnostic, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(completed.stdout + "\nSTDERR:\n" + completed.stderr)
        packet = parse_response(completed.stdout)
        facts = summary(job["job_id"])
        if packet["question_failed"]:
            reply = packet["reply"] or (
                "龍蝦使用的原生互動提問未能傳到這個頁面。"
                + ("本輪已取得的工具結果列在下方；請直接在這個聊天室繼續調整或回覆。" if facts else
                   "本輪未取得可顯示的工具結果，請在這裡補充需求；操作狀態需另行確認。"))
            status = "needs_reply"
            notice = "請直接在此聊天室回覆；這次提問傳遞失敗不等於實驗失敗或已獲准啟動。"
        else:
            if completed.returncode != 0 or packet["incomplete"]:
                raise ValueError("OpenClaw 未正常完成回覆；請先確認操作狀態，勿直接重送操作")
            if not packet["reply"]:
                raise ValueError("本輪沒有可顯示的文字回覆")
            reply, status, notice = packet["reply"], "complete", None
        with MUTEX:
            job.update(status=status, reply=reply, tool_summary=facts or None, notice=notice,
                       error=None, ended_at=stamp())
            save(job)
    except Exception as exc:
        try:
            facts = summary(job["job_id"])
        except Exception:
            facts = ""
        error = ("等候 OpenClaw 逾時；後台操作可能仍在進行，請先確認狀態，勿直接重送。"
                 if isinstance(exc, subprocess.TimeoutExpired) else str(exc))
        partial = packet.get("reply") if isinstance(packet, dict) else None
        with MUTEX:
            job.update(status="unknown", reply=("本輪回覆未完整完成：\n" + partial) if partial else None,
                       tool_summary=facts or None, notice=error, error=error, ended_at=stamp())
            save(job)
    finally:
        fcntl.flock(reservation.fileno(), fcntl.LOCK_UN)
        reservation.close()


def handle_request(request):
    try:
        op = request.get("op", "send")

        with MUTEX:
            if op == "health":
                return {
                    "ok": True,
                    "engine": "openclaw",
                    "capabilities_revision": "fleet_chat_v1",
                    "reply_bridge_revision": "chat_reply_bridge_v1",
                    "agent": AGENT,
                    "available": bool(
                        shutil.which("openclaw")
                    ),
                }

            if op == "status":
                return public(
                    load(request.get("job_id"))
                )

            if op != "send":
                raise ValueError("不支援的聊天室操作")

            message = request.get("message")

            if (
                not isinstance(message, str)
                or not message.strip()
                or len(message) > 6000
            ):
                raise ValueError(
                    "訊息必須為 1 至 6000 個字元"
                )

            message = message.strip()
            requested_scope = request.get("execution_scope", "auto")
            from chat_action_scope import prepare_turn
            if requested_scope not in {'auto', 'read_only', 'preview_only', 'create_only'}:
                raise ValueError('execution_scope不支援')
            conversation = request.get("conversation_id")
            job_id = request.get("request_id")

            path = job_path(job_id)
            job_path(conversation)

            fingerprint = hashlib.sha256(
                (conversation + "\0" + message).encode()
            ).hexdigest()

            if path.exists():
                previous = load(job_id)

                if (
                    previous.get("fingerprint")
                    != fingerprint or previous.get("execution_scope_input", "auto") != requested_scope
                ):
                    raise ValueError(
                        "相同 request_id 不可用於不同訊息"
                    )

                return public(previous)

            if not shutil.which("openclaw"):
                raise ValueError(
                    "Dashboard 的執行環境找不到 openclaw 指令"
                )

            STORE.mkdir(
                parents=True,
                exist_ok=True,
                mode=0o700,
            )

            reservation = (
                STORE / "agent.lock"
            ).open("a+")

            try:
                fcntl.flock(
                    reservation.fileno(),
                    fcntl.LOCK_EX | fcntl.LOCK_NB,
                )
            except BlockingIOError:
                reservation.close()
                raise ValueError(
                    "龍蝦正在處理上一則訊息，"
                    "請等待完成後再送出"
                )

            job = {
                "job_id": job_id,
                "conversation_id": conversation,
                "fingerprint": fingerprint,
                "user_message": message,
                "execution_scope_input": requested_scope,
                "owner": BOOT,
                "status": "queued",
                "reply": None,
                "error": None,
                "created_at": stamp(),
                "ended_at": None,
            }

            try:
                job["execution_engine"] = "native_agent_tool_loop"
                job["agent_session_key"] = "moos-native-v1-" + conversation
                job["native_agent_revision"] = "native_agent_v1"
                job["action_scope"] = prepare_turn(ROOT, job_id, message, requested_scope, native=True)
                save(job)

                threading.Thread(
                    target=worker,
                    args=(job, message, reservation),
                    daemon=True,
                ).start()

            except Exception:
                job.update(
                    status="unknown",
                    error="背景工作未能啟動，請檢查伺服器日誌。",
                    ended_at=stamp(),
                )
                save(job)
                reservation.close()
                raise

            return public(job)

    except (ValueError, OSError) as exc:
        return {
            "ok": False,
            "error": str(exc),
        }

# MOOS_RUNTIME_HEALTH_V1
_moos_env_original_handle_request = handle_request
def handle_request(request):
    result = _moos_env_original_handle_request(request)
    if isinstance(request, dict) and request.get('op') == 'health' and result.get('ok'):
        from moos_runtime_env import runtime_report
        result['runtime_environment'] = runtime_report(_moos_env_root)
    return result

# CHAT_QUESTION_TRANSPORT_V1
import sys as _question_module_sys
from chat_questions import handle as _question_handle, worker as _question_worker
_question_previous_handle_request = handle_request
def handle_request(request):
    return _question_handle(request, _question_previous_handle_request,
                            _question_module_sys.modules[__name__])
def worker(job, message, reservation):
    return _question_worker(job, message, reservation,
                            _question_module_sys.modules[__name__])


# MOOS_SKILLS_V1
_handle_before_skill_split = handle_request


def handle_request(request):
    result = _handle_before_skill_split(request)
    if isinstance(request, dict) and request.get('op') == 'health' and isinstance(result, dict):
        from moos_skill_catalog import REVISION, NAMES
        result['skills_revision'] = REVISION
        result['skill_module_count'] = len(NAMES)
        result['skill_loading'] = 'on_demand_instructions'
    return result
# END_MOOS_SKILLS_V1



# CHAT_ACTION_SCOPE_V1
_compose_before_action_scope = compose_message


def compose_message(prefix, message, job):
    from chat_action_scope import guide
    return _compose_before_action_scope(prefix + guide(job), message, job)


_handle_before_action_scope = handle_request


def handle_request(request):
    result = _handle_before_action_scope(request)
    if isinstance(request, dict) and request.get("op") == "health" and result.get("ok"):
        from chat_action_scope import REVISION
        result["chat_action_scope_revision"] = REVISION
        from chat_single_start import REVISION as SINGLE_START_REVISION
        result["chat_single_start_revision"] = SINGLE_START_REVISION
        result["chat_reply_presentation_revision"] = "chat_reply_presentation_v1"
        from chat_task_guidance import REVISION as TASK_GUIDANCE_REVISION
        result["chat_task_guidance_revision"] = TASK_GUIDANCE_REVISION
    return result
# END_CHAT_ACTION_SCOPE_V1


# Native OpenClaw remains the only orchestration owner.
_handle_before_native = handle_request

def handle_request(request):
    result = _handle_before_native(request)
    if isinstance(request, dict) and request.get('op') == 'health' and result.get('ok'):
        from chat_native_agent import READ_INDEX_REVISION, READ_RECEIPTS_REVISION, READ_BUNDLE_REVISION, PREVIEW_FIELDS_REVISION, EXPLICIT_STARTS_REVISION, STRUCTURED_GEOMETRY_REVISION
        result.update(native_agent_revision='native_agent_v1', workflow_engine='native_agent_tool_loop',
                      native_read_index_revision=READ_INDEX_REVISION,
                      native_read_receipts_revision=READ_RECEIPTS_REVISION,
                      native_read_bundle_revision=READ_BUNDLE_REVISION,
                      native_preview_fields_revision=PREVIEW_FIELDS_REVISION,
                      native_explicit_starts_revision=EXPLICIT_STARTS_REVISION,
                      structured_geometry_revision=STRUCTURED_GEOMETRY_REVISION,
                      skill_selection='agent_on_demand', multiple_skills_per_turn=True,
                      host_plan_dispatch=False, host_model_review=False,
                      native_autonomy_revision='native_autonomy_v1',
                      host_text_intent_routing=False, host_automatic_continuation=False,
                      eager_status_snapshot=False, readonly_followthrough_limit=0)
    return result
