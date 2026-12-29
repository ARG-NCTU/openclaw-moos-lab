"""Per-turn restrictions for the supported MOOS tool/router entry points.

This is an application guard, not an OS sandbox for an agent with arbitrary shell access.
Only the current, original user message can tighten the existing action policy.
"""
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import unicodedata

REVISION = 'chat_action_scope_v1'
TURN = re.compile(r'^([a-f0-9]{32})(?:[-_][A-Za-z0-9_-]+)?$')
READ_ACTIONS = frozenset({
    'get_status', 'get_guard_status', 'get_best', 'autopilot_status',
    'experiment_status', 'viewer_status', 'fleet_status', 'fleet_list',
    'fleet_get', 'fleet_preview', 'list_missions', 'get_mission',
    'get_current_parameters', 'validate_parameters', 'get_parameter_policy',
    'get_log_datasets', 'get_log_summary', 'get_log_quality', 'get_log_contacts',
})
CREATE_ACTIONS = frozenset({'create_mission', 'fleet_create'})
START_ACTIONS = frozenset({'experiment_start', 'repeat_start', 'fleet_start',
                           'optimizer_start', 'autopilot_start'})
SELECT_ACTIONS = frozenset({'select_mission', 'activate_mission', 'set_active_mission',
                            'switch_mission', 'set_mission', 'use_mission'})
VIEWER_ACTIONS = frozenset({'viewer_start', 'viewer_stop', 'viewer_restart'})
PARAMETER_ACTIONS = frozenset({'prepare_parameters', 'set_parameters', 'update_parameters',
                              'apply_best', 'apply_best_parameters'})
TOOL_ACTIONS = {
    'describe': (), 'skill_read': (), 'list': ('list_missions',),
    'status': ('experiment_status',), 'parameters': ('get_current_parameters',),
    'create': ('create_mission',), 'select': ('select_mission',),
    'start': ('validate_parameters', 'select_mission', 'experiment_start'),
    'run': ('validate_parameters', 'create_mission', 'select_mission', 'experiment_start'),
    'viewer_status': ('viewer_status',), 'viewer_start': ('viewer_start',),
    'fleet_status_then_preview': ('fleet_status', 'fleet_preview'),
    'fleet_preview': ('fleet_preview',), 'fleet_get': ('fleet_get',),
    'fleet_list': ('fleet_list',), 'fleet_status': ('fleet_status',),
    'fleet_create': ('fleet_create',), 'fleet_start': ('fleet_start',),
    'fleet_run': ('fleet_create', 'fleet_start'), 'fleet_stop': ('fleet_stop',),
    'runtime_check': ('get_mission', 'get_status', 'get_guard_status', 'autopilot_status', 'experiment_status', 'fleet_status', 'viewer_status'),
    'get_status': ('get_status',), 'get_guard_status': ('get_guard_status',),
    'autopilot_status': ('autopilot_status',), 'get_mission': ('get_mission',),
    'optimization_status': ('get_mission', 'get_best', 'get_status', 'autopilot_status', 'fleet_status', 'experiment_status'),
}
MODES = {'auto', 'read_only', 'preview_only', 'create_only'}
TERMINAL = {'complete', 'unknown', 'failed', 'error', 'cancelled'}


def now():
    return dt.datetime.now().astimezone().isoformat(timespec='seconds')


def _directory(root):
    return Path(root) / 'dashboard/logs/chat_scopes'


def _atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix='.scope-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, allow_nan=False)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


@contextlib.contextmanager
def _lock(root):
    directory = _directory(root)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / 'scope.lock').open('a+') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield directory


def _load(path):
    doc = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(doc, dict):
        raise ValueError('操作範圍紀錄格式錯誤')
    return doc


def classify(message, requested='auto'):
    if not isinstance(message, str) or not message.strip():
        raise ValueError('缺少本輪使用者原文，無法建立操作範圍')
    if requested not in MODES:
        raise ValueError('execution_scope 僅支援 auto、read_only、preview_only、create_only')
    raw = unicodedata.normalize('NFKC', message).casefold().replace('’', "'")
    text = re.sub(r'\s+', '', raw)
    def hit(pattern):
        return re.search(pattern, text, re.I) is not None
    no_start = hit(r'(?:不要|不得|禁止|不允許|不准|不需|不會|不)(?:直接|自動|再|重新)?(?:啟動|開始|執行)(?:任何|新的|新)?(?:實驗|模擬|任務|工作)?|(?:donot|don\x27t|never)(?:start|run|launch)|nostart')
    no_create = hit(r'(?:不要|不得|禁止|不允許)(?:建立|產生)(?:任何|新)?(?:任務|實驗)|(?:donot|don\x27t)create')
    no_select = hit(r'(?:不要|不得|禁止|不)(?:切換|選用|選擇)(?:目前|當前)?任務|(?:donot|don\x27t)(?:switch|select)')
    no_params = hit(r'(?:不要|不得|禁止|不)(?:修改|調整|變更)(?:任何|全域|目前|當前)?參數|(?:donot|don\x27t)(?:change|modify)parameters')
    no_viewer = hit(r'(?:不要|不得|禁止|不)(?:重新啟動|重啟|關閉|停止|修改|操作)(?:原生)?viewer|(?:donot|don\x27t)(?:restart|stop|change)viewer')
    strong_read = hit(r'(?:本次|本輪|這次)(?:只|僅)(?:允許)?(?:讀取|查詢)|(?:只|僅)允許讀取')
    create_only = hit(r'(?:本次|本輪|這次)?(?:只|僅)(?:允許)?建立(?:(?:一|1)個|這個|該)?(?:新(?:的)?)?(?:任務|版本|[，,、。；;]|$)|createonly')
    preview_only = hit(r'(?:只|僅)(?:為|允許)?(?:規劃|預覽)|previewonly')
    read_only = hit(r'唯讀|僅讀取|只讀取|readonly|read-only')
    if strong_read or no_create:
        mode = 'read_only'
    elif create_only:
        mode = 'create_only'
    elif preview_only:
        mode = 'preview_only'
    elif read_only:
        mode = 'read_only'
    else:
        mode = 'existing_policy'
    # An explicit API scope can narrow an auto result, never grant extra operations.
    if requested in {'read_only', 'preview_only'}:
        mode = requested
    elif requested == 'create_only' and mode == 'existing_policy':
        mode = requested
    ids = {}
    for key in ('mission_id', 'fleet_id'):
        matches = re.findall(r'(?<![a-z0-9_])'+key+r'\s*[`"\']?\s*[:=：]\s*[`"\']?([a-z][a-z0-9_]{2,47})(?![a-z0-9_])', raw)
        ids[key] = sorted(set(matches))
    policy = {'revision': REVISION, 'mode': mode,
            'restrictions': {'no_start': no_start, 'no_create': no_create,
                             'no_select': no_select, 'no_parameters': no_params,
                             'no_viewer': no_viewer},
            'expected_mission_id': ids['mission_id'][0] if len(ids['mission_id']) == 1 else None,
            'expected_fleet_id': ids['fleet_id'][0] if len(ids['fleet_id']) == 1 else None,
            'ambiguous_identity': len(ids['mission_id']) > 1 or len(ids['fleet_id']) > 1,
            'message_sha256': hashlib.sha256(message.encode('utf-8')).hexdigest()}
    from chat_single_start import contract
    bound = contract(message, policy)
    if bound:
        policy['single_start_contract'] = bound
    else:
        from chat_task_guidance import detect
        task = detect(message, policy)
        if task:
            policy['task_guidance'] = task
    return policy


def prepare_turn(root, turn_id, message, requested='auto', native=False):
    if not isinstance(turn_id, str) or not re.fullmatch('[a-f0-9]{32}', turn_id):
        raise ValueError('本輪識別碼格式無效')
    if native:
        from chat_native_agent import classify as native_classify
        classified = native_classify(message, requested)
    else:
        classified = classify(message, requested)
    policy = dict(classified, turn_id=turn_id, created_at=now(), state='active')
    with _lock(root) as directory:
        target = directory / (turn_id + '.json')
        if target.exists():
            raise ValueError('本輪操作範圍已存在，不可覆寫或擴張')
        active_path = directory / 'active.json'
        if active_path.exists():
            previous = _load(active_path)
            old_id = previous.get('turn_id')
            if isinstance(old_id, str) and re.fullmatch('[a-f0-9]{32}', old_id):
                old_path = directory / (old_id + '.json')
                if old_path.is_file():
                    old = _load(old_path)
                    old.update(state='closed', ended_at=now(), reason='superseded_by_new_turn')
                    _atomic(old_path, old)
        _atomic(target, policy)
        _atomic(active_path, {'turn_id': turn_id})
    return policy


def close_turn(root, job):
    if job.get('status') not in TERMINAL or not job.get('action_scope'):
        return
    turn_id = job['job_id']
    with _lock(root) as directory:
        path = directory / (turn_id + '.json')
        if not path.is_file():
            return
        policy = _load(path)
        policy.update(state='closed', ended_at=now(), reason=job['status'])
        _atomic(path, policy)
        job['action_scope'] = dict(policy)
        active = directory / 'active.json'
        if active.exists() and _load(active).get('turn_id') == turn_id:
            active.unlink()


def _policy(root, request, actions):
    # Read-only routes can retain legacy request IDs and remain available after a turn.
    if all(a in READ_ACTIONS for a in actions):
        return None
    rid = request.get('request_id')
    match = TURN.fullmatch(rid) if isinstance(rid, str) else None
    directory = _directory(root)
    active_path = directory / 'active.json'
    active = _load(active_path).get('turn_id') if active_path.exists() else None
    turn_id = match[1] if match else None
    if active and turn_id != active:
        raise ValueError('chat_scope_denied：聊天回合進行中，修改操作必須使用本輪 request_id')
    path = directory / (str(turn_id) + '.json')
    if path.is_file():
        policy = _load(path)
        if policy.get('turn_id') != turn_id or policy.get('revision') != REVISION:
            raise ValueError('chat_scope_denied：操作範圍紀錄無效')
        if policy.get('state') != 'active':
            raise ValueError('chat_scope_denied：該聊天回合已結束，禁止延遲或重放修改操作')
        return policy
    if active:
        raise ValueError('chat_scope_denied：本輪操作範圍遺失，未執行修改')
    if turn_id and (Path(root)/'dashboard/logs/chat'/f'{turn_id}.json').is_file():
        raise ValueError('chat_scope_denied：舊聊天回合未登錄操作範圍，請建立新回合')
    return None  # Standalone legacy calls outside a chat keep their original contract.


def _check(policy, request, actions):
    if not policy:
        return
    mode = policy['mode']
    flags = policy['restrictions']
    forbidden = set(policy.get('forbidden_actions', []))
    if 'viewer_start' in forbidden:
        if 'fleet_start' in actions and request.get('viewer', True) is not False:
            raise ValueError('chat_scope_denied：禁止啟動 Viewer 時，多船啟動必須明確指定 viewer=false')
        if any(action in {'experiment_start','repeat_start'} for action in actions):
            raise ValueError('chat_scope_denied：現有單船啟動入口會同時操作 Viewer，無法遵守本輪禁止 Viewer 啟動的條件；未啟動')
    from chat_single_start import enforce
    enforce(policy, request, actions)
    for action in actions:
        if action in policy.get('forbidden_actions', []):
            raise ValueError('chat_scope_denied：本輪明確禁止 '+action)
        if mode in {'read_only', 'preview_only'} and action not in READ_ACTIONS:
            raise ValueError('chat_scope_denied：本輪僅允許讀取／預覽，禁止 '+action)
        if mode == 'create_only' and action not in READ_ACTIONS | CREATE_ACTIONS:
            raise ValueError('chat_scope_denied：本輪只建立任務，禁止 '+action)
        if flags.get('no_start') and action in START_ACTIONS:
            raise ValueError('chat_scope_denied：使用者明確禁止啟動，禁止 '+action)
        if flags.get('no_create') and action in CREATE_ACTIONS:
            raise ValueError('chat_scope_denied：使用者明確禁止建立任務')
        if flags.get('no_select') and action in SELECT_ACTIONS:
            raise ValueError('chat_scope_denied：使用者明確禁止切換任務')
        if flags.get('no_parameters') and action in PARAMETER_ACTIONS:
            raise ValueError('chat_scope_denied：使用者明確禁止修改參數')
        if flags.get('no_viewer') and action in VIEWER_ACTIONS:
            raise ValueError('chat_scope_denied：使用者明確禁止操作 Viewer')
        if action in CREATE_ACTIONS:
            if policy.get('ambiguous_identity'):
                raise ValueError('chat_scope_denied：本輪有多個任務 ID，請先釐清目標')
            mission = policy.get('expected_mission_id')
            fleet = policy.get('expected_fleet_id')
            if mission and (action != 'create_mission' or request.get('mission_id') != mission):
                raise ValueError('chat_scope_denied：建立的 mission_id 與本輪指定值不符')
            actual_fleet = (request.get('plan') or {}).get('fleet_id')
            if fleet and (action != 'fleet_create' or actual_fleet != fleet):
                raise ValueError('chat_scope_denied：建立的 fleet_id 與本輪指定值不符')


def _require_native_preview_speeds(root, request):
    """Check declared fields, not the natural-language intent or expected values."""
    rid = request.get('request_id')
    match = TURN.fullmatch(rid) if isinstance(rid, str) else None
    if not match:
        return
    path = _directory(root) / (match[1] + '.json')
    if not path.is_file():
        return
    scope = _load(path)
    if not scope.get('native_preview_fields_revision'):
        return
    plan = request.get('plan')
    if not isinstance(plan, dict):
        return  # The existing schema validator handles malformed plans.
    triangle, boats = plan.get('triangle'), plan.get('boats')
    if isinstance(triangle, dict) and 'boats' not in plan:
        fields = [('plan.triangle', triangle)]
    elif isinstance(boats, list) and 'triangle' not in plan:
        fields = [(f'plan.boats[{i}]', boat) for i, boat in enumerate(boats)
                  if isinstance(boat, dict)]
    else:
        return
    missing = [f'{path}.{key}' for path, entry in fields
               for key in ('speed', 'return_speed') if key not in entry]
    if missing:
        detail = ', '.join(missing[:8])
        if len(missing) > 8:
            detail += f'（共 {len(missing)} 個）'
        raise ValueError('原生 Agent 預覽缺少明確速度欄位：' + detail +
                         '。請按使用者規格補齊；本次未預覽，也未套用預設值。')


def enforce_action(root, request):
    if not isinstance(request, dict):
        return
    from chat_semantic_flow import enforce as enforce_semantic
    if enforce_semantic(root, request, 'action'):
        return
    action = request.get('action')
    if action == 'fleet_preview':
        _require_native_preview_speeds(root, request)
    from chat_task_guidance import check_request
    check_request(root, request, action)
    # Reads also enforce explicit mission selection for create-only read-back.
    if action == 'get_mission':
        rid = request.get('request_id', '')
        match = TURN.fullmatch(rid) if isinstance(rid, str) else None
        path = _directory(root) / ((match[1] if match else '') + '.json')
        if path.is_file():
            policy = _load(path)
            expected = policy.get('expected_mission_id')
            if not policy.get('native_agent_revision') and (policy.get('mode') == 'create_only' or policy.get('single_start_contract')) and expected and request.get('mission_id') != expected:
                raise ValueError('chat_scope_denied：請明確讀回本輪指定 mission_id，不可讀取目前選定任務代替')
    policy = _policy(root, request, (action,))
    _check(policy, request, (action,))
    if policy:
        from chat_single_start import check_bound_mutation
        check_bound_mutation(root, request, policy)


def enforce_tool(root, request):
    if not isinstance(request, dict):
        return
    from chat_semantic_flow import enforce as enforce_semantic
    if enforce_semantic(root, request, 'tool'):
        return
    op = request.get('op', 'describe')
    actions = TOOL_ACTIONS.get(op)
    if op in {'fleet_preview', 'fleet_status_then_preview'}:
        _require_native_preview_speeds(root, request)
    if actions is None:
        raise ValueError('不支援的工具操作')
    from chat_task_guidance import check_request
    check_request(root, request, op)
    _check(_policy(root, request, actions), request, actions)


def guide(job):
    scope = job.get('action_scope') or {}
    if scope.get('native_agent_revision'):
        from chat_native_agent import guide as native_guide
        return native_guide(job)
    display = dict(scope)
    task = scope.get('task_guidance')
    if task:
        display['task_guidance'] = {k: task[k] for k in ('kind', 'skill', 'fleet_id') if k in task}
        display['task_guidance']['plan_bound'] = bool(task.get('plan'))
    return ('\n【本輪後端操作範圍，模型不可擴張】\n'+json.dumps(display, ensure_ascii=False)+
            '\n僅依本輪原文操作。只建立時用 create 或 fleet_create，不能用 run/start/repeat_start。'
            '禁止透過其他 request_id、HTTP 或直接啟動程序繞過範圍。'
            'get_mission 必須指定本輪 mission_id。失敗時保留錯誤，不得改跑舊任務。'
            '建立、讀回、切換、啟動與完成分別回報，不可由查詢既有設定推論新任務建立成功。\n')


def _rows(root, turn_id):
    from chat_bridge import evidence
    return evidence(turn_id)


def reconcile_reply(root, job):
    """Create-only replies are generated from actual same-turn primitive receipts."""
    scope = job.get('action_scope') or {}
    if scope.get('native_agent_revision'):
        if job.get('status') in TERMINAL:
            from chat_native_agent import observe
            observe(root, job)
        return
    if scope.get('single_start_contract'):
        from chat_single_start import reconcile
        reconcile(root, job, _rows(root, job['job_id']))
        return
    if job.get('status') != 'complete' or scope.get('mode') != 'create_only':
        return
    if job.get('scope_reply_revision') == REVISION:
        return
    rows = _rows(root, job['job_id'])
    creates = [r for r in rows if (r.get('request') or {}).get('action') in CREATE_ACTIONS
               and r['result'].get('ok') is True]
    gets = [r for r in rows if (r.get('request') or {}).get('action') in {'get_mission', 'fleet_get'}
            and r['result'].get('ok') is True]
    denied = [r for r in rows if r['result'].get('error_code') == 'chat_scope_denied']
    expected = scope.get('expected_mission_id')
    if expected:
        creates = [r for r in creates if r['request'].get('mission_id') == expected]
        gets = [r for r in gets if r['request'].get('mission_id') == expected]
    lines = ['本輪任務建立驗收（依後端工具回執）']
    if creates:
        created = creates[-1]
        item = created['result'].get('data') or {}
        identity = item.get('mission_id') or item.get('fleet_id') or created['request'].get('mission_id')
        lines.append('建立成功：'+str(identity))
        for key in ('revision', 'context', 'fleet_dir'):
            if item.get(key) is not None:
                lines.append(key+'：'+str(item[key]))
        if gets:
            got = gets[-1]['result'].get('data') or {}
            # Compare parsed coordinate values, not only matching text formatting.
            req = created['request']
            def coordinates(value):
                if isinstance(value, str):
                    return [[float(v) for v in p.split(',')] for p in value.split(':')]
                return value
            try:
                equal = (got.get('mission_id') == identity
                         and (not item.get('revision') or got.get('revision') == item['revision'])
                         and coordinates(req.get('waypoints')) == coordinates(got.get('waypoints'))
                         and coordinates(req.get('return_point')) == coordinates(got.get('return_point')))
            except (ValueError, TypeError):
                equal = False
            if req.get('action') == 'create_mission' and equal:
                lines.append('航點與返航點讀回一致。')
            else:
                lines.append('已有設定查詢回執，尚未確認其內容與建立請求完全一致。')
            for key in ('mission_id', 'waypoints', 'return_point'):
                if got.get(key) is not None:
                    lines.append(key+'：'+str(got[key]))
        else:
            lines.append('尚未取得新任務設定讀回成功的回執，不能宣稱核對完成。')
    else:
        lines.append('沒有本輪建立成功的回執，不能宣稱新任務已建立。')
        if gets:
            lines.append('已取得設定查詢結果，但查詢既有任務不代表本輪建立成功。')
    if denied:
        lines.append('後端已拒絕超出本輪範圍的操作：'+', '.join(sorted({str((r.get('request') or {}).get('action') or (r.get('request') or {}).get('op')) for r in denied})))
    # Preserve errors that a subsequent status/read call must not hide.
    failures = [r for r in rows if (r.get('request') or {}).get('action') in CREATE_ACTIONS
                and r['result'].get('ok') is not True]
    if failures:
        lines.append('建立錯誤：'+str(failures[-1]['result'].get('error') or '請查看原始回執'))
    lines.append('本輪受控入口未獲准切換任務、啟動實驗或操作 Viewer；既有工作的狀態須另行查詢。')
    job['model_reply'] = job.get('reply')
    job['reply'] = '\n'.join(lines)
    job['tool_summary'] = job['reply']
    job['scope_reply_revision'] = REVISION


def check_create_preflight(root, request):
    """Fresh read-only observations; no creation when active state is unknown."""
    if not isinstance(request, dict) or request.get('action') not in CREATE_ACTIONS:
        return
    policy = _policy(root, request, (request['action'],))
    if not policy or (policy.get('mode') not in {'create_only', 'semantic_execute'} and not policy.get('native_agent_revision')):
        return
    from moos_chat_context import collect
    report = collect()
    observations = report.get('observations') or {}
    failures = []
    for name in ('fleet', 'moos', 'guard', 'autopilot', 'experiment'):
        entry = observations.get(name) or {}
        data = entry.get('data') or {}
        if entry.get('ok') is not True:
            failures.append(name + ': 狀態無法確認')
            continue
        state = data.get('state') or {}
        if data.get('active') is True or data.get('status') in {'starting','running','stopping','paused'} or state.get('status') in {'starting','running','stopping','paused'}:
            failures.append(name + ': 有活動工作')
        if name in {'fleet', 'experiment'} and data.get('active') is not False:
            failures.append(name + ': 缺少明確 active=false')
        if name == 'guard':
            if data.get('safe_to_recover') is not True or data.get('lab_process_count') != 0:
                failures.append('guard: 程序或資源狀態不允許建立')
            if not isinstance(data.get('locks'), dict) or any(data['locks'].values()):
                failures.append('guard: 鎖定狀態不明或資源使用中')
        if name == 'moos':
            if (data.get('controller') or {}).get('active') is not False:
                failures.append('moos: controller 狀態不明或活動中')
            if not isinstance(data.get('locks'), dict) or any(data['locks'].values()):
                failures.append('moos: 鎖定狀態不明或資源使用中')
        if name == 'autopilot' and data.get('active') is not False and state.get('status') not in {'idle','stopped','complete','failed','error'}:
            failures.append('autopilot: 缺少停止／完成證據')
    _atomic(_directory(root)/(policy['turn_id']+'.preflight.json'),
            {'checked_at':now(), 'request_id':request.get('request_id'),
             'ok':not failures, 'failures':failures, 'report':report})
    if failures:
        raise ValueError('chat_scope_denied：建立前唯讀檢查未通過；'+ '；'.join(failures))
