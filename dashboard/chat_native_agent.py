"""Native Agent integration. No host-generated plans, model reviewer or action dispatcher.

The Agent owns tool choice and sequencing. This module only supplies compact context,
explicit negative limits for the controlled API and passive receipt observations.
It is not an OS sandbox and does not add MOOS capabilities.
"""
import hashlib
import json
from pathlib import Path
import re
import unicodedata

REVISION = 'native_agent_v1'
SESSION_PREFIX = 'moos-native-v1-'


def classify(message, requested='auto'):
    from chat_action_scope import REVISION as SCOPE_REVISION, MODES
    if not isinstance(message, str) or not message.strip():
        raise ValueError('缺少本輪使用者原文')
    if requested not in MODES:
        raise ValueError('execution_scope 不支援')
    raw = unicodedata.normalize('NFKC', message).casefold().replace('’', "'")
    text = re.sub(r'\s+', '', raw)
    # These rules only tighten explicit limits, never select tools or grant an operation.
    # In particular, a local "先唯讀檢查" is not a whole-turn readonly limit.
    hit = lambda p: re.search(p, text, re.I) is not None
    whole = r'(?:^|[。；;])(?:請)?(?:本輪|本次|這次)?'
    mode = 'existing_policy'
    if hit(r'(?:本輪|本次|這次)(?:只|僅)(?:允許)?(?:唯讀|讀取|查詢)|(?:只|僅)允許讀取|(?:本輪|本次|這次)(?:為|是)?唯讀') or re.search(r'^\s*(?:read[- ]only(?:\s+(?:only|request))?\s*[:：.]|(?:this (?:turn|request) is|only perform) read[- ]only)', raw):
        mode = 'read_only'
    elif hit(whole+r'(?:只|僅)(?:做|為|允許)?(?:預覽|規劃)') or re.search(r'^\s*(?:please\s+)?(?:only\s+(?:preview|plan)|preview\s+only)\b',raw):
        mode = 'preview_only'
    elif hit(whole+r'(?:只|僅)(?:允許)?建立(?:新的|新|一個|這個|該|多船|單船|三船|四船|編隊|航點)*(?:任務|版本)') or re.search(r'^\s*(?:please\s+)?(?:only\s+create|create\s+only)\b',raw):
        mode = 'create_only'
    # The API ceiling is independent of wording; it never widens a text restriction.
    if requested in {'read_only','preview_only'}:
        mode = requested
    elif requested == 'create_only' and mode == 'existing_policy':
        mode = 'create_only'
    neg = r'(?:不要|不得|禁止|不允許|不准|不需|請勿|勿|(?:do not|don\x27t|never)\s*)'
    neg_compact = neg.replace('do not', 'donot')
    forbidden = set()
    from chat_action_scope import CREATE_ACTIONS, START_ACTIONS, SELECT_ACTIONS, PARAMETER_ACTIONS, VIEWER_ACTIONS
    # Clause boundaries keep "不要啟動Viewer" from disabling simulation starts.
    clauses = re.split(r'[，,。；;\n]', raw)
    for clause in clauses:
        c = re.sub(r'\s+', '', clause)
        if not re.search(neg_compact, c):
            continue
        if re.search(neg_compact+r'(?:建立|產生|create)', c):
            forbidden.update(CREATE_ACTIONS)
        if re.search(neg_compact+r'(?:切換|選擇|選用|switch|select)', c):
            forbidden.update(SELECT_ACTIONS)
        if re.search(neg_compact+r'(?:修改|調整|變更|change|modify)(?:任何|全域|目前|當前)?(?:參數|parameters)', c):
            forbidden.update(PARAMETER_ACTIONS)
        viewer = re.search(neg_compact+r'(?:重新啟動|重啟|啟動|開始|停止|關閉|操作|修改|start|launch|restart|stop|change)(?:原生|the)?viewer', c)
        if viewer:
            verb = viewer.group(0)
            if re.search(r'重啟|重新啟動|restart', verb): forbidden.add('viewer_restart')
            elif re.search(r'停止|關閉|stop', verb): forbidden.add('viewer_stop')
            elif re.search(r'啟動|開始|start|launch', verb): forbidden.add('viewer_start')
            else: forbidden.update(VIEWER_ACTIONS)
        # Match only an unqualified/runtime-object prohibition; no Viewer false positive.
        if re.search(neg_compact+r'(?:直接|自動|再|重新)?(?:啟動|開始|執行|start|run|launch)(?:(?:任何|新的|新)?(?:實驗|模擬|任務|工作|experiments?|simulations?|missions?|anything))?(?=$|[！!？?])', c):
            forbidden.update(START_ACTIONS)
    ids = {}
    for key in ('mission_id','fleet_id'):
        matches = re.findall(r'(?<![a-z0-9_])'+key+r'\s*[`"\x27]?\s*[:=：]\s*[`"\x27]?([a-z][a-z0-9_]{2,47})(?![a-z0-9_])', raw)
        ids[key] = sorted(set(matches))
    return {'revision': SCOPE_REVISION, 'native_agent_revision': REVISION, 'mode': mode,
            'restrictions': {}, 'forbidden_actions': sorted(forbidden),
            'expected_mission_id': ids['mission_id'][0] if len(ids['mission_id']) == 1 else None,
            'expected_fleet_id': ids['fleet_id'][0] if len(ids['fleet_id']) == 1 else None,
            'ambiguous_identity': False, 'message_sha256': hashlib.sha256(message.encode()).hexdigest()}


def guide(job):
    scope = job.get('action_scope') or {}
    limits = {k: scope.get(k) for k in ('mode','forbidden_actions','expected_mission_id','expected_fleet_id')}
    return ('\n【原生 Agent 模式】\n'
            '由你理解使用者原文，自行選擇工具、按需讀取一個或多個 Skills，並依工具結果決定下一步。'
            'Skills 是工作指引，並非獨立 Agent；沒有每輪只能用一個模組的限制。'
            '讀取既有工作指引是已允許的內部唯讀步驟，不需再次徵求使用者准許。'
            '使用者不必指定模組。檢查、建立、讀回、啟動可在同輪串接，但須符合使用者授權。'
            '一般聊天直接回答；缺少必要資訊才用原生問題工具或普通文字追問。'
            '已要求且資料完整的操作，請實際呼叫工具，勿以「我先讀取」或預備文字當成任務結果。'
            '工具參數仍用工具規定的 JSON；不必輸出主機用的 JSON 計畫或送交另一個模型核准。'
            '新任務的純預覽可使用 fleet_preview，不需先建立；建立後用成功回執中的 ID、版本或 fleet_dir 讀回。'
            '不要把歷史設定當成新計畫，也不要自行換成範例。'
            '只建立用 create/fleet_create；收到啟動授權後才用對應的啟動工具。'
            '沿用既有受控入口、欄位驗證、程序鎖、request_id 和冪等規則，不繞過錯誤。'
            '本輪 request_id 以 '+job['job_id']+' 加步驟後綴；不同操作用不同後綴。'
            '多船啟動若禁止啟動 Viewer，請明確使用 viewer=false；單船現有啟動入口會自動操作 Viewer，遇到衝突須說明限制。'
            '未知結果或逾時先查狀態，不能盲目重送修改。回報已做、未做及真實回執，保留自然語言對話。'
            '\n本輪受控入口的額外限制：'+json.dumps(limits,ensure_ascii=False)+'\n')


def session_key(job):
    return job.get('agent_session_key') or 'moos-dashboard-' + job['conversation_id']


def recent_receipts(root, job):
    """Bounded migration handoff from this conversation, data only, never authorization."""
    from chat_bridge import evidence
    items=[]
    paths=[]
    for path in (Path(root)/'dashboard/logs/chat').glob('*.json'):
        if not re.fullmatch('[a-f0-9]{32}', path.stem) or path.stem == job['job_id']:
            continue
        try:
            if path.stat().st_size > 1024*1024: continue
            row=json.loads(path.read_text())
            if row.get('conversation_id') == job['conversation_id']:
                paths.append(row)
        except (OSError,ValueError): pass
    for row in sorted(paths,key=lambda r:r.get('created_at',''))[-3:]:
        for receipt in evidence(row['job_id']):
            req=receipt.get('request') or {}; action=req.get('action') or req.get('op')
            if action not in {'fleet_preview','fleet_create','fleet_get','create_mission','get_mission','fleet_start','experiment_start'}:
                continue
            item={'turn_id':row['job_id'],'observed_at':receipt.get('observed_at'),
                  'request':req,'result':receipt['result']}
            # A receipt is kept whole or omitted: never truncate JSON geometry halfway.
            if len(json.dumps(item,ensure_ascii=False))<=6500: items.append(item)
    selected=[];used=0
    for item in reversed(items):
        size=len(json.dumps(item,ensure_ascii=False))
        if used+size>10000: continue
        selected.append(item);used+=size
        if len(selected)>=4: break
    return list(reversed(selected))


def observe(root,job):
    """Passive observations, not a task-completion verdict and never a replay trigger."""
    from chat_bridge import evidence
    rows=evidence(job['job_id'])
    primitives=[r for r in rows if (r.get('request') or {}).get('action')]
    job['operation_result']={'revision':REVISION,'kind':'receipt_observation',
        'receipt_scope':'Action Router/moos_chat_tool; external tool receipts may not be included',
        'status':'receipts_observed' if primitives else 'no_router_receipts',
        'receipts':[{'action':r['request']['action'],'request_id':r.get('request_id'),
                     'ok':r['result'].get('ok'),'observed_at':r.get('observed_at')} for r in primitives],
        'task_completion_verified':False,'automatic_replay':False}
    if not primitives and job.get('status')=='complete' and re.search(r'我(?:先|將|會)|讓我|\bI will\b|\bI\x27ll\b|\blet me\b', str(job.get('reply') or ''), re.I):
        text='本輪未記錄 Action Router 操作回執；聊天已結束不等於任務已執行。其他工具須查看各自結果。'
        job['notice']='\n'.join(dict.fromkeys(x for x in (job.get('notice'),text) if x))
