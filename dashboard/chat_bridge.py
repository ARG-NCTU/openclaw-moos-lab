"""Noninteractive reply decoding and per-turn verified MOOS tool evidence."""
import datetime as dt
import json
import os
import re
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(os.environ.get('OPENCLAW_MOOS_LAB_ROOT', Path(__file__).resolve().parents[1])).expanduser().resolve()
STORE = ROOT / 'dashboard/logs/chat_turns'
TURN = re.compile(r'^([a-f0-9]{32})(?:[-_][A-Za-z0-9_-]+)?$')
DIAGNOSTIC = re.compile(r'[^\w]*(?:ask[ _-]*user|askuserquestion|request_user_input)\s*(?:failed|failure|unavailable|not supported|error)[^\w]*', re.I)
COMPLETION_REVISION = 'reply_completion_v1'
LENGTH_REASONS = {'length', 'max_tokens', 'max_output_tokens', 'max_completion_tokens', 'token_limit'}


def completion_info(document, result, texts):
    """Use terminal metadata before transport success; never infer action outcomes."""
    meta = result.get('meta')
    meta = meta if isinstance(meta, dict) else {}
    completion = meta.get('completion')
    completion = completion if isinstance(completion, dict) else {}
    reasons = []
    for source in (document, result, meta, completion):
        for key in ('stopReason', 'finishReason', 'stop_reason', 'finish_reason'):
            value = source.get(key)
            if isinstance(value, str):
                reasons.append(value.lower())
    truncated = any(reason in LENGTH_REASONS for reason in reasons)
    # Compatibility with a CLI which emits its own truncation payload only.
    # A quotation embedded in an ordinary answer is not sufficient evidence.
    truncated = truncated or any(re.fullmatch(
        r"(?:⚠️?\s*)?Reply truncated at the model's output token limit\. "
        r"The text above is partial [—-] ask to continue it\.", text.strip()) for text in texts)
    agent = meta.get('agentMeta')
    agent = agent if isinstance(agent, dict) else {}
    usage = agent.get('lastCallUsage')
    usage = usage if isinstance(usage, dict) else {}
    budget = {key: usage[key] for key in ('input', 'output', 'total')
              if isinstance(usage.get(key), (int, float)) and not isinstance(usage.get(key), bool)}
    if isinstance(agent.get('contextTokens'), int):
        budget['context_tokens'] = agent['contextTokens']
    return {'truncated': bool(truncated), 'stop_reasons': list(dict.fromkeys(reasons)),
            'token_budget': budget}


def is_question_diagnostic(text):
    return isinstance(text, str) and DIAGNOSTIC.fullmatch(text.strip()) is not None


def parse_response(stdout):
    decoder = json.JSONDecoder()
    offset = 0
    candidates = []
    while True:
        position = stdout.find('{', offset)
        if position < 0:
            break
        try:
            document, length = decoder.raw_decode(stdout[position:])
            offset = position + length
        except ValueError:
            offset = position + 1
            continue
        if not isinstance(document, dict):
            continue
        result = document.get('result', document)
        if isinstance(result, dict) and any(k in result for k in ('payloads', 'final')):
            candidates.append((document, result))
    if not candidates:
        if is_question_diagnostic(stdout.strip()):
            return {'reply': '', 'question_failed': True, 'incomplete': True}
        raise ValueError('OpenClaw 未回傳可辨識的對話 JSON；請查看該輪診斷日誌')
    document, result = candidates[-1]
    payloads = result.get('payloads') or []
    texts = [p['text'].strip() for p in payloads if isinstance(p, dict) and
             isinstance(p.get('text'), str) and p['text'].strip()] if isinstance(payloads, list) else []
    final = result.get('final')
    if isinstance(final, str) and final.strip():
        texts.append(final.strip())
    question_failed = any(is_question_diagnostic(t) for t in texts)
    normal = [t for t in texts if not is_question_diagnostic(t)]
    if isinstance(final, str) and final.strip() and not is_question_diagnostic(final):
        reply = final.strip()
    else:
        reply = '\n\n'.join(dict.fromkeys(normal))
    meta = result.get('meta') or {}
    completion = completion_info(document, result, texts)
    incomplete = (completion['truncated'] or document.get('ok') is False or document.get('status') in {'error', 'timeout', 'failed'} or
                  isinstance(meta, dict) and bool(meta.get('error') or meta.get('aborted')))
    return {'reply': reply, 'question_failed': question_failed, 'incomplete': bool(incomplete),
            **completion}


def record_tool(request, result):
    if not isinstance(request, dict):
        return
    request_id = request.get('request_id')
    if not isinstance(request_id, str):
        return
    match = TURN.fullmatch(request_id)
    if not match:
        return
    turn_id = match[1]
    directory = STORE / turn_id
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix='.tool-', dir=directory)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump({'turn_id': turn_id, 'request_id': request_id,
                       'observed_at': dt.datetime.now().astimezone().isoformat(timespec='seconds'),
                       'op': request.get('op'), 'request': request, 'result': result},
                      stream, ensure_ascii=False, allow_nan=False)
        Path(name).replace(directory / f'{time.time_ns()}_{uuid.uuid4().hex[:8]}.json')
    finally:
        Path(name).unlink(missing_ok=True)


def evidence(turn_id):
    if not isinstance(turn_id, str) or not re.fullmatch(r'[a-f0-9]{32}', turn_id):
        raise ValueError('Invalid chat turn ID')
    rows = []
    for path in sorted((STORE/turn_id).glob('*.json'))[-32:]:
        try:
            if path.stat().st_size > 1024*1024:
                continue
            row = json.loads(path.read_text(encoding='utf-8'))
            if row.get('turn_id') == turn_id and isinstance(row.get('result'), dict):
                rows.append(row)
        except (OSError, ValueError, TypeError):
            continue
    return rows


def failure_text(result):
    if result.get('error'):
        return str(result['error'])[:1000]
    for step in reversed(result.get('steps') or []):
        response = step.get('response') or {}
        if response.get('error'):
            return str(response['error'])[:1000]
    return '請查看工具回執；未確認所有步驟完成'


def _latest_summary(turn_id):
    rows = evidence(turn_id)
    if not rows:
        return ''
    # Later calls supersede validation errors that the agent corrected itself.
    row = rows[-1]
    result = row['result']
    op = row.get('op') or 'unknown'
    if result.get('ok') is not True:
        return f'本輪最後的工具操作未成功（{op}）：\n' + failure_text(result)
    data = result.get('data') or {}
    if op == 'optimization_status':
        mission = result.get('selected_mission') or {}
        best = result.get('mission_best') or {}
        optimizer = result.get('optimizer_session') or {}
        return ('目前選定任務：'+str(mission.get('mission_id'))+'；revision：'+str(mission.get('revision'))+
                '\n該任務最佳結果：available='+str(best.get('available'))+'；status='+str(best.get('status'))+
                '\n全域控制器最近session：'+str(optimizer.get('session_id'))+'；tested_candidates='+str(optimizer.get('tested_candidates'))+
                '\n上述為不同統計範圍，不可推定為同一組參數的執行次數。'+
                '\n觀測時間：'+str(result.get('observed_at')))
    if op in {'fleet_preview', 'fleet_create', 'fleet_run', 'fleet_get'}:
        plan = result.get('configuration') or data
        if plan.get('boat_count') is not None:
            labels = {'fleet_preview': '預覽已驗證，尚未啟動', 'fleet_create': '任務版本已建立，尚未啟動',
                      'fleet_get': '已讀取任務設定', 'fleet_run': '已取得啟動回執，完成狀態另行查詢'}
            lines = [f"任務：{plan.get('fleet_id')}｜{plan['boat_count']} 艘｜{labels[op]}",
                     f"時間倍率：{plan.get('warp')}"]
            for boat in plan.get('boats', [])[:12]:
                route = ' → '.join(f'({p[0]},{p[1]})' for p in boat.get('waypoints', [])[:12])
                lines.append(f"{boat.get('name')}：起點 {boat.get('start')}；航線 {route}；"
                             f"返航點 {boat.get('return_point')}；巡航 {boat.get('speed')}、返航 {boat.get('return_speed')} m/s")
            if len(plan.get('boats', [])) > 12:
                lines.append('此處顯示前 12 艘，完整設定保存在工具回執。')
            if result.get('job_id'):
                lines.append(f"工作 ID：{result['job_id']}｜回執狀態：{result.get('status')}")
            return '\n'.join(lines)
    if op == 'fleet_list':
        rows = data.get('fleets') or []
        return '已讀取多船任務版本：\n' + '\n'.join(f"{r.get('fleet_id')}：{r.get('boat_count')} 艘，倍率 {r.get('warp')}" for r in rows[:20])
    if op in {'fleet_start', 'fleet_stop', 'fleet_status'}:
        state = data if op == 'fleet_status' else result
        job = state.get('job') or {}
        lines = [f"多船工具回執：{state.get('status')}｜工作 ID：{state.get('job_id') or job.get('job_id')}"]
        for name, boat in job.get('boats', {}).items():
            lines.append(f"{name}：{boat.get('status')}，完成證據：{boat.get('completion_evidence') or '尚未確認'}")
        if state.get('status') in {'starting', 'running', 'stopping'}:
            lines.append('這是執行／清理中的狀態，不代表所有船已完成。')
        return '\n'.join(lines)
    return f'已取得工具回執：{op}。任務是否完成仍須依實際狀態確認。'


def summary(turn_id):
    rows = evidence(turn_id)
    text = _latest_summary(turn_id)
    mutations = {'run', 'start', 'create', 'select', 'fleet_run', 'fleet_start', 'fleet_stop', 'fleet_create'}
    last_mutation = next((row for row in reversed(rows) if row.get('op') in mutations), None)
    if last_mutation and last_mutation is not rows[-1] and last_mutation['result'].get('ok') is not True:
        return ('本輪操作未成功：' + failure_text(last_mutation['result']) +
                '\n下方是後續查詢結果，不代表該操作已成功：\n' + text)
    return text
