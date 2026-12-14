"""Dashboard transport for OpenClaw 2026.8.1 question.list/get/resolve RPCs.

Question answers resolve an existing Gateway record; they never start another agent turn.
"""
import datetime as dt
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
from pathlib import Path

REVISION = 'chat_questions_v1'
IDS = re.compile(r'^[a-f0-9]{32}$')
RPC_LOCK = threading.RLock()
CACHE = {}


def root():
    return Path(os.environ.get('OPENCLAW_MOOS_LAB_ROOT', Path(__file__).resolve().parents[1])).resolve()


def atomic(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix='.question-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(doc, stream, ensure_ascii=False)
        Path(name).replace(path)
    finally:
        Path(name).unlink(missing_ok=True)


def decode(text):
    decoder = json.JSONDecoder()
    pos, values = 0, []
    while True:
        begin = text.find('{', pos)
        if begin < 0:
            break
        try:
            doc, size = decoder.raw_decode(text[begin:])
            pos = begin + size
            if isinstance(doc, dict):
                values.append(doc)
        except ValueError:
            pos = begin + 1
    if not values:
        raise ValueError('Gateway 未回傳可辨識的 JSON')
    value = values[-1]
    if value.get('ok') is False or value.get('error'):
        raise ValueError('Gateway 拒絕問題 API；請執行提問連線檢查確認權限與版本')
    return value.get('result', value)


def rpc(method, params):
    if method not in {'question.list', 'question.get', 'question.resolve', 'chat.history'}:
        raise ValueError('不支援的提問 RPC')
    executable = shutil.which('openclaw')
    if not executable:
        raise ValueError('Dashboard 環境找不到 openclaw')
    command = [executable, 'gateway', 'call', method, '--params',
               json.dumps(params, ensure_ascii=False), '--timeout', '8000', '--json']
    try:
        done = subprocess.run(command, cwd=root(), stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, encoding='utf-8', errors='replace', timeout=11, shell=False)
    except subprocess.TimeoutExpired:
        raise ValueError('問題 API 連線逾時；回答可能已送達，系統不會自動重送，請重新查詢')
    if done.returncode:
        # Keep credentials, other conversations and arbitrary CLI diagnostics out of browser responses.
        reason = (done.stderr + done.stdout).lower()
        if any(word in reason for word in ('scope', 'forbidden', 'unauthoriz', 'permission')):
            raise ValueError('目前 Gateway 身分沒有問題 API 權限；未更動權限，也未送出回答')
        if 'unknown method' in reason or 'method not found' in reason:
            raise ValueError('目前 Gateway 不支援 question API；請先確認 OpenClaw 版本')
        raise ValueError('Gateway 問題 API 執行失敗；請執行提問連線檢查取得診斷')
    result = decode(done.stdout)
    if not isinstance(result, dict):
        raise ValueError('Gateway 問題 API 回應格式無效')
    return result


def connection_check():
    packet = rpc('question.list', {})
    if not isinstance(packet.get('questions'), list):
        raise ValueError('question.list 回應不符合已驗證格式')
    return {'ok': True, 'revision': REVISION, 'question_api': 'available',
            'pending_count': sum(r.get('status') == 'pending' for r in packet['questions']),
            'questions_created': False, 'answers_submitted': False, 'agent_turns_started': 0}


def context(conversation):
    if not isinstance(conversation, str) or not IDS.fullmatch(conversation):
        raise ValueError('對話識別碼格式無效')
    jobs = []
    for path in (root() / 'dashboard/logs/chat').glob('*.json'):
        if not IDS.fullmatch(path.stem):
            continue
        try:
            doc = json.loads(path.read_text())
            if doc.get('conversation_id') == conversation and IDS.fullmatch(str(doc.get('job_id', ''))):
                jobs.append(doc)
        except (OSError, ValueError):
            pass
    if not jobs:
        raise ValueError('這個聊天室尚無後端對話紀錄')
    jobs.sort(key=lambda j: j.get('created_at', ''))
    agent = os.environ.get('MOOS_CHAT_AGENT', 'main')
    short = 'moos-dashboard-' + conversation
    shorts = {short} | {j['agent_session_key'] for j in jobs if isinstance(j.get('agent_session_key'), str)}
    return jobs, shorts | {'agent:' + agent + ':' + key for key in shorts}, agent


def state_dir(conversation):
    return root() / 'dashboard/logs/chat_questions' / conversation


def record_path(conversation, question_id):
    return state_dir(conversation) / (hashlib.sha256(question_id.encode()).hexdigest() + '.json')


def associated_job(record, jobs):
    # A run ID, when known, has precedence; old Gateway versions may omit it.
    for job in reversed(jobs):
        if job.get('gateway_run_id') and job['gateway_run_id'] == record.get('runId'):
            return job['job_id']
    created = record.get('createdAtMs', 0)
    for job in reversed(jobs):
        try:
            when = dt.datetime.fromisoformat(job['created_at']).timestamp() * 1000
            if created >= when - 1000:
                return job['job_id']
        except (ValueError, KeyError):
            continue
    return None


def ordinary(record):
    return not any(q.get('isSecret') or q.get('secretStore') or q.get('resource')
                   for q in record.get('questions', []))


def clean_record(record, job_id):
    result = {key: record.get(key) for key in ('id', 'status', 'createdAtMs', 'expiresAtMs', 'runId')}
    result.update(job_id=job_id, supported=ordinary(record))
    result['questions'] = []
    if ordinary(record):
        for q in record.get('questions', [])[:3]:
            result['questions'].append({key: q.get(key) for key in
                ('questionId', 'header', 'question', 'options', 'multiSelect', 'isOther')})
        if record.get('status') == 'answered':
            result['answers'] = record.get('answers')
    else:
        result['notice'] = '這是機密或特殊人工步驟，請使用原生安全介面處理；此頁不接收密碼或憑證。'
    return result


def merge_saved(item, old):
    if item.get('createdAtMs') != old.get('createdAtMs'):
        return item  # A reused external ID is a new question, never an old approval.
    for field in ('answer_state', 'answer_fingerprint', 'resolution_started_ms',
                  'gateway_confirmed_ms', 'submitted_answers', 'submitted_action'):
        if field in old:
            item[field] = old[field]
    if item.get('status') == 'pending' and old.get('status') in ('answered', 'cancelled') and old.get('answer_state') == 'confirmed':
        item['status'] = old['status']  # A list RPC started before the answer committed.
        if old.get('answers'):
            item['answers'] = old['answers']
    if item.get('status') in ('answered', 'cancelled') and old.get('answer_state') in ('unknown', 'submitting'):
        if ((item['status'] == 'answered' and item.get('answers') == old.get('submitted_answers')) or
                (item['status'] == 'cancelled' and old.get('submitted_action') == 'skip')):
            item['answer_state'] = 'confirmed'
            item['gateway_confirmed_ms'] = int(time.time()*1000)
        else:
            item['answer_state'] = 'resolved_elsewhere'
    return item


def list_questions(conversation, force=False):
    jobs, keys, agent = context(conversation)
    with RPC_LOCK:
        cached = CACHE.get(conversation)
        if not force and cached and time.monotonic() - cached[0] < 3:
            return cached[1]
        packet = rpc('question.list', {})
        if not isinstance(packet.get('questions'), list):
            raise ValueError('question.list 回應格式無效')
        seen = set()
        rows = []
        for record in packet['questions']:
            if not isinstance(record, dict) or record.get('sessionKey') not in keys:
                continue
            if record.get('agentId') not in (None, agent):
                continue
            if not isinstance(record.get('id'), str) or not isinstance(record.get('questions'), list):
                continue
            item = clean_record(record, associated_job(record, jobs))
            path = record_path(conversation, item['id'])
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with path.with_suffix('.lock').open('a+') as stream:
                fcntl.flock(stream, fcntl.LOCK_EX)
                if path.is_file():
                    item = merge_saved(item, json.loads(path.read_text()))
                if item['status'] == 'pending' and item.get('expiresAtMs', 0) <= time.time()*1000:
                    item['status'] = 'expired'
                atomic(path, item)
            rows.append(item)
            seen.add(item['id'])
        directory = state_dir(conversation)
        terminal_reads = 0
        for path in sorted(directory.glob('*.json'), key=lambda p: p.stat().st_mtime_ns, reverse=True):
            try:
                item = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if item.get('id') in seen:
                continue
            if item.get('status') == 'pending':
                # list() only returns pending records. get() retains terminal state briefly.
                terminal = None
                if terminal_reads < 1 and item.get('expiresAtMs', 0) > time.time()*1000:
                    terminal_reads += 1
                    try:
                        terminal = rpc('question.get', {'id': item['id']}).get('question')
                    except ValueError:
                        pass
                with path.with_suffix('.lock').open('a+') as stream:
                    fcntl.flock(stream, fcntl.LOCK_EX)
                    item = json.loads(path.read_text())
                    if isinstance(terminal, dict) and terminal.get('sessionKey') in keys:
                        item = merge_saved(clean_record(terminal, item.get('job_id')), item)
                    elif item.get('status') == 'pending':
                        item['status'] = 'expired' if item.get('expiresAtMs', 0) <= time.time()*1000 else 'unavailable'
                    atomic(path, item)
            rows.append(item)
        rows.sort(key=lambda r: r.get('createdAtMs') or 0)
        result = {'ok': True, 'revision': REVISION, 'questions': rows[-30:],
                  'pending_count': sum(r.get('status') == 'pending' for r in rows),
                  'latest_job_id': jobs[-1]['job_id']}
        CACHE[conversation] = time.monotonic(), result
        return result


def validate_answers(record, answers):
    if not isinstance(answers, dict):
        raise ValueError('answers 必須是各問題 ID 對應字串陣列')
    questions = record.get('questions', [])
    if set(answers) != {q['questionId'] for q in questions}:
        raise ValueError('請回答全部問題，不可加入其他問題的答案')
    for q in questions:
        values = answers[q['questionId']]
        if not isinstance(values, list) or not values or len(values) > 64 or any(
                not isinstance(v, str) or not v.strip() or len(v) > 4096 for v in values):
            raise ValueError('每題需要非空白答案')
        if not q.get('multiSelect') and len(values) != 1:
            raise ValueError('單選題只能送出一個答案')
        labels = {o['label'] for o in q.get('options', [])}
        if labels and not q.get('isOther') and any(v not in labels for v in values):
            raise ValueError('這題僅接受列出的選項')
    return answers


def answer(request):
    conversation = request.get('conversation_id')
    jobs, keys, agent = context(conversation)
    question_id = request.get('question_id')
    if not isinstance(question_id, str) or not 1 <= len(question_id) <= 512:
        raise ValueError('問題識別碼無效')
    path = record_path(conversation, question_id)
    if not path.is_file():
        raise ValueError('請先在這個聊天室載入問題，再提交回答')
    action = request.get('action', 'answer')
    if action not in ('answer', 'skip'):
        raise ValueError('不支援的回答動作')
    document = {'action': action, 'answers': request.get('answers') if action == 'answer' else None}
    fingerprint = hashlib.sha256(json.dumps(document, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    lock = path.with_suffix('.lock')
    with lock.open('a+') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        saved = json.loads(path.read_text())
        if request.get('created_at_ms') is not None and request['created_at_ms'] != saved.get('createdAtMs'):
            raise ValueError('問題已更新，請重新閱讀目前卡片；未送出答案')
        if saved.get('answer_state') in {'confirmed', 'submitting', 'unknown'}:
            if saved.get('answer_fingerprint') != fingerprint:
                raise ValueError('這個問題已有不同回答或送達狀態未知；請重新查詢，未送出第二份答案')
            return {'ok': True, 'duplicate': True, 'status': saved['answer_state'],
                    'job_id': saved.get('job_id'), 'question_id': question_id}
        fresh = rpc('question.get', {'id': question_id}).get('question')
        if not isinstance(fresh, dict) or fresh.get('sessionKey') not in keys or fresh.get('agentId') not in (None, agent):
            raise ValueError('問題不屬於這個聊天室，未送出答案')
        if fresh.get('status') != 'pending' or fresh.get('expiresAtMs', 0) <= time.time()*1000:
            raise ValueError('問題已回答、取消或過期，未送出第二份答案')
        if fresh.get('createdAtMs') != saved.get('createdAtMs'):
            raise ValueError('問題已更新，請重新載入目前卡片；未送出答案')
        if not ordinary(fresh):
            raise ValueError('此頁不接受機密或特殊人工步驟輸入')
        params = {'id': question_id}
        if action == 'skip':
            params['cancel'] = True
        else:
            params['answers'] = {'answers': validate_answers(fresh, request.get('answers'))}
        saved.update(answer_state='submitting', answer_fingerprint=fingerprint,
                     submitted_action=action, submitted_answers=params.get('answers'),
                     resolution_started_ms=int(time.time()*1000))
        atomic(path, saved)  # Durable fence BEFORE the one permitted resolve invocation.
        try:
            resolved = rpc('question.resolve', params)
            if resolved.get('status') not in ('answered', 'cancelled'):
                raise ValueError('Gateway 未確認答案已接受')
        except Exception:
            saved.update(answer_state='unknown')
            atomic(path, saved)
            CACHE.pop(conversation, None)
            raise
        saved.update(status=resolved['status'], answer_state='confirmed',
                     gateway_confirmed_ms=int(time.time()*1000))
        if resolved.get('answers'):
            saved['answers'] = resolved['answers']
        atomic(path, saved)
        CACHE.pop(conversation, None)
        return {'ok': True, 'status': 'confirmed', 'question_status': resolved['status'],
                'job_id': saved.get('job_id'), 'question_id': question_id, 'agent_turns_started': 0}


def timestamp_ms(value):
    if isinstance(value, (int, float)):
        return value * 1000 if value < 100000000000 else value
    if isinstance(value, str):
        try:
            return dt.datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()*1000
        except ValueError:
            return 0
    return 0


def sync_reply(conversation, chat):
    jobs, keys, agent = context(conversation)
    candidates = []
    for path in state_dir(conversation).glob('*.json'):
        row = json.loads(path.read_text())
        if row.get('answer_state') == 'confirmed' and row.get('job_id'):
            candidates.append(row)
    if not candidates:
        return {'ok': True, 'reply': None}
    row = max(candidates, key=lambda r: r.get('resolution_started_ms', 0))
    job = chat.load(row['job_id'])
    if job.get('status') == 'complete':
        return {'ok': True, **chat.public(job), 'recovered': False}
    # Live worker owns its own reply. No second turn or overlapping state writer.
    if job.get('status') in ('queued', 'running'):
        return {'ok': True, 'reply': None, 'job_id': job['job_id'], 'status': job['status']}
    packet = rpc('chat.history', {'sessionKey': 'agent:'+agent+':'+job.get('agent_session_key', 'moos-dashboard-'+conversation), 'limit': 60})
    for message in reversed(packet.get('messages', [])):
        if not isinstance(message, dict) or message.get('role') != 'assistant':
            continue
        if timestamp_ms(message.get('timestamp')) < row['resolution_started_ms']:
            continue
        if row.get('runId') and message.get('runId') and message['runId'] != row['runId']:
            continue
        content = message.get('content')
        if not isinstance(content, list) or any(c.get('type') in ('toolCall', 'tool_use', 'tool_call') for c in content if isinstance(c, dict)):
            continue
        if message.get('stopReason') not in ('stop', 'end_turn'):
            continue
        text = '\n\n'.join(c.get('text', '') for c in content if isinstance(c, dict) and c.get('type') == 'text').strip()
        if not text:
            continue
        with chat.MUTEX:
            job = chat.load(job['job_id'])
            if job.get('status') not in ('queued', 'running', 'complete'):
                from chat_bridge import summary
                job.update(status='complete', reply=text, notice='已從原對話讀回回答後的最終文字；未重送任務。',
                           error=None, tool_summary=summary(job['job_id']) or None, ended_at=chat.stamp())
                chat.save(job)
        return {'ok': True, **chat.public(job), 'recovered': True}
    return {'ok': True, 'reply': None, 'job_id': job['job_id'], 'status': 'awaiting_original_reply'}


def handle(request, previous, chat):
    try:
        op = request.get('op', 'send')
        if op == 'questions':
            return list_questions(request.get('conversation_id'), force=request.get('refresh') is True)
        if op == 'question_answer':
            return answer(request)
        if op == 'question_sync':
            return sync_reply(request.get('conversation_id'), chat)
        if op == 'send':
            conversation = request.get('conversation_id')
            if isinstance(conversation, str) and IDS.fullmatch(conversation):
                try:
                    context(conversation)
                except ValueError:
                    pass  # First turn has no pending question to supersede.
                else:
                    _, keys, agent = context(conversation)
                    pending = rpc('question.list', {}).get('questions')
                    if not isinstance(pending, list):
                        raise ValueError('無法確認原對話是否仍在等待回答，未送出新訊息')
                    if any(isinstance(r, dict) and r.get('status') == 'pending' and
                           r.get('sessionKey') in keys and r.get('agentId') in (None, agent) for r in pending):
                        return {'ok': False, 'error': '原對話仍有待回答問題，請先在問題卡片回答；未建立第二個操作請求。'}
        result = previous(request)
        if op == 'health' and result.get('ok'):
            from chat_bridge import COMPLETION_REVISION
            result['question_bridge_revision'] = REVISION
            result['question_transport'] = 'gateway_question_rpc'
            result['reply_completion_revision'] = COMPLETION_REVISION
        return result
    except (ValueError, OSError) as exc:
        return {'ok': False, 'error': str(exc)}


def worker(job, message, reservation, chat):
    """Native Agent invocation; one guarded readonly continuation may follow a read pause."""
    from chat_bridge import parse_response, summary
    packet, process = None, None
    output = chat.job_path(job['job_id']).with_suffix('.stdout.log')
    error_output = output.with_name(job['job_id']+'.stderr.log')
    try:
        with chat.MUTEX:
            job.update(status='running', agent_deadline_ms=int(time.time()*1000)+900000)
            chat.save(job)
        prompt = chat.compose_message(chat.PREFIX, message, job)
        deadline = time.monotonic()+920
        call_index = 0
        while True:
            remaining = max(1, int(deadline-time.monotonic()))
            command = [shutil.which('openclaw') or 'openclaw', 'agent', '--agent', chat.AGENT,
                       '--session-key', job.get('agent_session_key', 'moos-dashboard-'+job['conversation_id']),
                       '--message', prompt,
                       '--thinking', 'off', '--timeout', str(min(900, remaining)), '--json']
            if call_index:
                output = chat.job_path(job['job_id']).with_name(job['job_id']+'.followthrough1.stdout.log')
                error_output = output.with_name(job['job_id']+'.followthrough1.stderr.log')
            for path in (output, error_output):
                path.touch(mode=0o600, exist_ok=True)
                path.chmod(0o600)
            packet = None
            invocation = {'index':call_index, 'stdout_path':str(output), 'stderr_path':str(error_output),
                          'status':'running', 'continuation':bool(call_index)}
            job.setdefault('native_invocations', []).append(invocation)
            with chat.MUTEX:
                chat.save(job)
            with output.open('w') as out, error_output.open('w') as err:
                process = subprocess.Popen(command, cwd=chat.ROOT, stdin=subprocess.DEVNULL,
                                           stdout=out, stderr=err, shell=False, start_new_session=True)
                process.wait(timeout=max(1, deadline-time.monotonic()))
            stdout = output.read_text(encoding='utf-8', errors='replace')
            packet = parse_response(stdout)
            completion = {key: packet.get(key) for key in ('incomplete','truncated','stop_reasons','token_budget')}
            job['native_completion'] = completion
            invocation.update(status='returned', returncode=process.returncode, completion=completion)
            if (not job.get('native_agent_revision') or process.returncode != 0
                    or packet.get('incomplete') or packet.get('question_failed') or not packet.get('reply')):
                break
            from chat_native_followthrough import decide, continuation_message
            decision = decide(chat.ROOT, job, packet, prompt, rpc)
            job.setdefault('followthrough_checks', []).append(decision)
            if not decision['continue']:
                break
            if deadline-time.monotonic()<30:
                job['followthrough_checks'][-1] = dict(decision, **{'continue':False,'reason':'time_budget_exhausted'})
                break
            # The same active, readonly scope and native session are retained.
            # No MOOS request is dispatched or replayed by this worker.
            job['followthrough_count']=1
            job['followthrough_revision']='native_followthrough_v1'
            prompt=continuation_message(chat.ROOT,job)
            call_index+=1
        facts = summary(job['job_id'])
        if packet.get('truncated'):
            budget = packet.get('token_budget') or {}
            detail = ('；最後一次模型呼叫 input={input}、output={output}、context={context_tokens}'
                      .format(**budget) if all(k in budget for k in ('input', 'output', 'context_tokens')) else '')
            raise ValueError('模型因 token／長度上限中斷（length）' + detail +
                             '。本輪回覆不完整；操作是否成功須依工具回執與最新工作狀態確認。'
                             '系統未自動續跑或重送，請先查詢狀態。')
        if packet['question_failed']:
            reply = packet['reply'] or '龍蝦提出了互動問題。下方會同步原問題；若已過期，會明確顯示，請勿重送啟動。'
            status, notice = 'needs_reply', '請查看聊天室下方的問題卡片；提交答案會回到原問題，不會重送操作。'
        else:
            if process.returncode != 0 or packet['incomplete'] or not packet['reply']:
                raise ValueError('OpenClaw 本輪未正常完成；請查看問題卡片及工具回執，勿直接重送操作。')
            reply, status, notice = packet['reply'], 'complete', None
        with chat.MUTEX:
            job.update(status=status, reply=reply, notice=notice, tool_summary=facts or None,
                       error=None, ended_at=chat.stamp())
            chat.save(job)
    except Exception as exc:
        if isinstance(exc, subprocess.TimeoutExpired) and process is not None:
            process.kill()  # CLI only. Gateway task outcome remains explicitly unknown.
            process.wait()
        try:
            facts = summary(job['job_id'])
        except Exception:
            facts = ''
        error = ('等候原回合逾時；工具結果與原提問仍可查詢，未重送任務。'
                 if isinstance(exc, subprocess.TimeoutExpired) else str(exc))
        with chat.MUTEX:
            partial = packet.get('reply') if packet else None
            if packet and packet.get('truncated'):
                job['reply_completion'] = {key: packet.get(key) for key in
                                           ('truncated', 'stop_reasons', 'token_budget')}
                partial = ('⚠️ 本輪模型回覆因長度限制中斷；下方是未完成的部分文字，'
                           '不代表已啟動或完成任務。請以工具回執與工作狀態為準。\n\n' + partial) if partial else error
            job.update(status='unknown', reply=partial,
                       error=error, notice=error, tool_summary=facts or None, ended_at=chat.stamp())
            chat.save(job)
    finally:
        fcntl.flock(reservation.fileno(), fcntl.LOCK_UN)
        reservation.close()
