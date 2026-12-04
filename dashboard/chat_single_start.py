"""Bounded, evidence-based support for explicitly authorized existing single runs.

No model call, mission creation, process launch, or policy bypass lives here.
All mission reads and runtime mutations retain the existing controlled entry points.
"""
import json
import math
from pathlib import Path
import re
import shlex
import time
import unicodedata
import uuid

REVISION = 'chat_single_start_v1'
PARAMETERS = ('survey_speed_alt', 'survey_lead', 'survey_lead_damper',
              'survey_capture_radius', 'survey_slip_radius', 'return_speed')


def contract(message, policy):
    """Only narrow an already unrestricted turn; never grant authorization."""
    if policy.get('mode') != 'existing_policy' or policy.get('ambiguous_identity'):
        return None
    text = unicodedata.normalize('NFKC', message).casefold()
    if not re.search(r'm\s*/\s*s|公尺/秒', text) or re.search(r'\bknot\w*\b|海浬|節', text):
        return None
    if not (re.search(r'明確授權[^。\n]{0,60}啟動', text) and
            '既有' in text and '單船' in text and
            re.search(r'op\s*[:=]\s*["\x27`]?start\b', text)):
        return None
    mission = policy.get('expected_mission_id')
    if not mission or any(policy.get('restrictions', {}).get(k) for k in ('no_start', 'no_select')):
        return None
    revisions = set(re.findall(r'\brevision\s*[:=]\s*["\x27`]?([a-f0-9]{12})\b', text))
    if len(revisions) != 1:
        return None
    values = {}
    for key in PARAMETERS + ('warp', 'timeout'):
        # Dedicated scalar lines only; ambiguous/missing fields do not produce a recipe.
        matches = re.findall(r'^\s*'+key+r'\s*[:=]\s*(-?\d+(?:\.\d+)?)\b[^\n]*$', text, re.M)
        if len(matches) != 1:
            return None
        value = float(matches[0])
        if not math.isfinite(value):
            return None
        if key in ('warp', 'timeout'):
            if not value.is_integer():
                return None
            value = int(value)
        values[key] = value
    return {'mission_id': mission, 'revision': next(iter(revisions)),
            'parameters': {key: values[key] for key in PARAMETERS},
            'warp': values['warp'], 'timeout': values['timeout'], 'mode': 'single'}


def enforce(policy, request, actions):
    bound = policy.get('single_start_contract')
    if not bound:
        return
    from chat_action_scope import READ_ACTIONS
    mutations = [action for action in actions if action not in READ_ACTIONS]
    if not mutations:
        return
    if any(action not in {'select_mission', 'experiment_start'} for action in mutations):
        raise ValueError('chat_scope_denied：本輪只允許既有單船 start；禁止建立、fleet、repeat、最佳化及 Viewer 生命週期操作')
    turn = policy['turn_id']
    if request.get('op') == 'start':
        expected_id = turn+'-start'
    elif request.get('action') == 'select_mission':
        expected_id = turn+'-start-select'
    elif request.get('action') == 'experiment_start':
        expected_id = turn+'-start-start'
    else:
        raise ValueError('chat_scope_denied：請使用本輪受控 start 請求，不另行組合修改操作')
    if request.get('request_id') != expected_id:
        raise ValueError('chat_scope_denied：本輪單次啟動必須沿用固定 request_id：'+expected_id)
    if request.get('op') == 'start' or request.get('action') == 'select_mission':
        if request.get('mission_id') != bound['mission_id']:
            raise ValueError('chat_scope_denied：啟動／選用的 mission_id 與本輪授權不符')
    if request.get('op') == 'start' or request.get('action') == 'experiment_start':
        actual = request.get('parameters')
        if (not isinstance(actual, dict) or any(type(v) not in (int, float) or not math.isfinite(v) for v in actual.values()) or
                actual != bound['parameters'] or type(request.get('warp')) is not int or type(request.get('timeout')) is not int or
                request.get('warp') != bound['warp'] or request.get('timeout') != bound['timeout']):
            raise ValueError('chat_scope_denied：參數、warp、timeout 必須與本輪明確指定值完全相同')


def policy_for(root, request):
    match = re.fullmatch(r'([a-f0-9]{32})(?:[-_][A-Za-z0-9_-]+)?', str(request.get('request_id', '')))
    if not match:
        return None
    path = Path(root)/'dashboard/logs/chat_scopes'/(match[1]+'.json')
    if path.is_file():
        value = json.loads(path.read_text())
        if value.get('turn_id') == match[1]:
            return value
    return None


def compact_report(report):
    """Keep action-relevant state; full observations remain on disk."""
    result = {'observed_at': report.get('observed_at'), 'observations': {}}
    for name, row in report.get('observations', {}).items():
        data = row.get('data') or {}
        out = {key: data[key] for key in ('status', 'active', 'checked_at', 'locks',
               'lab_process_count', 'safe_to_recover', 'community', 'moos_port', 'warp') if key in data}
        if name == 'moos':
            out['controller'] = {'active': (data.get('controller') or {}).get('active')}
        if name == 'autopilot':
            out['state'] = {'status': (data.get('state') or {}).get('status')}
        if isinstance(data.get('job'), dict):
            out['last_job'] = {key: data['job'][key] for key in
                              ('job_id', 'mission_id', 'mode', 'status', 'fleet_id', 'boat_count') if key in data['job']}
            out['last_job_is_historical'] = data.get('active') is False
        result['observations'][name] = {'ok': row.get('ok'), 'source': row.get('source'), 'data': out}
        if row.get('error'):
            result['observations'][name]['error'] = row['error']
    return result


def compact_read(receipt, action):
    """New read aliases have compact output; Router retains its full raw receipt."""
    raw = receipt.get('data') or (receipt.get('result') or {}).get('data') or {}
    fields = ('status', 'active', 'checked_at', 'locks', 'lab_process_count', 'safe_to_recover')
    data = {key: raw[key] for key in fields if key in raw}
    if isinstance(raw.get('controller'), dict):
        data['controller'] = {'active': raw['controller'].get('active')}
    if isinstance(raw.get('state'), dict):
        data['state'] = {'status': raw['state'].get('status')}
    fleet = raw.get('fleet')
    if isinstance(fleet, dict):
        data['fleet'] = {key: fleet[key] for key in ('status', 'active', 'checked_at') if key in fleet}
    return {'ok': receipt.get('ok') is True, 'action': action,
            'request_id': receipt.get('request_id'), 'ended_at': receipt.get('ended_at'),
            'data': data, **({'error': receipt['error']} if receipt.get('error') else {})}


def idle_failures(report):
    failures = []
    for name in ('moos', 'fleet', 'experiment', 'guard', 'autopilot'):
        row = (report.get('observations') or {}).get(name) or {}
        data = row.get('data') or {}
        if row.get('ok') is not True:
            failures.append(name+': 狀態無法確認')
            continue
        if data.get('status') in {'starting', 'running', 'stopping', 'paused'} or data.get('active') is True:
            failures.append(name+': 有活動工作')
        if name in {'fleet', 'experiment', 'autopilot'} and data.get('active') is not False:
            failures.append(name+': 缺少 active=false')
        if name in {'moos', 'guard'}:
            locks = data.get('locks')
            if not isinstance(locks, dict) or any(locks.get(key) is not False for key in ('optimizer', 'experiment', 'batch')):
                failures.append(name+': 程序鎖未確認釋放')
        if name == 'moos' and (data.get('controller') or {}).get('active') is not False:
            failures.append('moos: controller 未確認停止')
        if name == 'guard' and (data.get('lab_process_count') != 0 or data.get('safe_to_recover') is not True):
            failures.append('guard: 程序或資源尚未確認閒置')
        if name == 'autopilot' and (data.get('state') or {}).get('status') in {'running', 'starting', 'stopping', 'paused'}:
            failures.append('autopilot: state 有活動工作')
    return failures


def mission_read(request):
    from action_router import route
    return route({'action': 'get_mission', 'mission_id': request['mission_id'],
                  'request_id': request['request_id']+'-mission-'+uuid.uuid4().hex[:8]})


def runtime_check(root, request):
    from chat_action_scope import _atomic
    from moos_chat_context import collect
    receipt = mission_read(request)
    mission = receipt.get('data') or {}
    report = collect()
    failures = idle_failures(report)
    if receipt.get('ok') is not True or mission.get('mission_id') != request['mission_id']:
        failures.append('指定任務讀回失敗')
    if mission.get('revision') != request['expected_revision']:
        failures.append('任務 revision 與預期不符')
    policy = policy_for(root, request)
    bound = (policy or {}).get('single_start_contract')
    if bound and (request['mission_id'] != bound['mission_id'] or request['expected_revision'] != bound['revision']):
        failures.append('查核目標與本輪單船授權不符')
    result = {'ok': receipt.get('ok') is True, 'op': 'runtime_check', 'read_only': True,
              'revision': REVISION, 'request_id': request['request_id'],
              'mission': {k: mission[k] for k in ('mission_id', 'revision', 'context', 'waypoints', 'return_point') if k in mission},
              'ready_to_start': not failures, 'failures': failures,
              'mission_receipt_id': receipt.get('request_id'),
              **compact_report(report)}
    _atomic(Path(root)/'dashboard/logs/chat_checks'/(request['request_id']+'.json'),
            {'created_epoch': time.time(), 'request': request, 'result': result, 'full_report': report})
    return result


def check_bound_mutation(root, request, policy):
    """Require same-turn preflight, re-read revision, retain existing runtime locks."""
    bound = policy.get('single_start_contract')
    if not bound or request.get('action') not in {'select_mission', 'experiment_start'}:
        return
    # The existing Router will return this exact canonical receipt without rerunning.
    # Scope, request ID, target and parameter checks still ran before this point.
    if (Path(root)/'dashboard/logs/requests'/(request['request_id']+'.json')).is_file():
        return
    check_id = policy['turn_id']+'-check'
    path = Path(root)/'dashboard/logs/chat_checks'/(check_id+'.json')
    if not path.is_file():
        raise ValueError('chat_scope_denied：尚未取得本輪 runtime_check，未切換或啟動')
    saved = json.loads(path.read_text())
    result = saved.get('result') or {}
    age = time.time()-saved.get('created_epoch', 0)
    mission = result.get('mission') or {}
    if (not 0 <= age <= 120 or result.get('ready_to_start') is not True or
            mission.get('mission_id') != bound['mission_id'] or mission.get('revision') != bound['revision']):
        raise ValueError('chat_scope_denied：本輪檢查未通過、已逾120秒或任務版本不符，請重新 runtime_check')
    # Small fresh reads at each mutation; never replay the original start.
    import mission_service
    current = mission_service.profile(bound['mission_id'])
    if current.get('revision') != bound['revision']:
        raise ValueError('chat_scope_denied：任務版本在檢查後改變，未繼續操作')
    if request.get('action') == 'experiment_start' and mission_service.selected() != bound['mission_id']:
        raise ValueError('chat_scope_denied：目前選用任務不是本輪指定任務，未啟動')
    from moos_chat_context import collect
    failures = idle_failures(collect())
    if failures:
        raise ValueError('chat_scope_denied：啟動前狀態已改變；'+'；'.join(failures))


def guide(root, job):
    bound = (job.get('action_scope') or {}).get('single_start_contract')
    if not bound:
        return ''
    turn = job['job_id']
    tool = 'python3 '+shlex.quote(str(Path(root)/'dashboard/moos_chat_tool.py'))+' '
    commands = [
        {'op': 'skill_read', 'skill': 'moos-runtime-control', 'request_id': turn+'-skill'},
        {'op': 'runtime_check', 'request_id': turn+'-check', 'mission_id': bound['mission_id'], 'expected_revision': bound['revision']},
        {'op': 'start', 'request_id': turn+'-start', 'mission_id': bound['mission_id'],
         'parameters': bound['parameters'], 'warp': bound['warp'], 'timeout': bound['timeout']},
    ]
    return ('\n【本輪既有單船執行請求：'+REVISION+'】\n'
            '任務已存在。本輪依序使用以下完整命令，不自行建立 planner、不搜尋目錄、'
            '不讀歷史 best、不改用 fleet_run／run／repeat_start。'
            '先讀 Skill，再做 runtime_check；只有 ready_to_start=true 才使用 start。'
            '檢查失敗立即回報。start 僅提交一次，結果不明時只查 status。'
            '取得啟動回執後立即用10行內回報，不能因後續查詢失敗而重送 start。\n'+
            '\n'.join(tool+shlex.quote(json.dumps(command, ensure_ascii=False)) for command in commands)+'\n')


def reconcile(root, job, rows):
    bound = (job.get('action_scope') or {}).get('single_start_contract')
    if not bound or job.get('status') != 'complete' or job.get('single_reply_revision') == REVISION:
        return
    starts = [row for row in rows if (row.get('request') or {}).get('action') == 'experiment_start']
    lines = ['本輪單船啟動驗收（依實際工具回執）']
    if starts:
        row = starts[-1]
        result = row.get('result') or {}
        lines.append('request_id：'+str(row.get('request_id')))
        lines.append('觀測時間：'+str(result.get('ended_at') or row.get('observed_at')))
        payload = result.get('result') or {}
        service = payload.get('service') or {}
        data = service.get('data') or payload.get('data') or result.get('data') or {}
        actual = data.get('job') or {}
        if result.get('ok') is True:
            lines.append('已取得成功啟動回執；航行完成須另查工作狀態。')
            lines.append('job_id：'+str(actual.get('job_id') or data.get('job_id') or '回執未提供'))
            lines.append('mode：'+str(actual.get('mode') or data.get('mode') or '回執未提供'))
            lines.append('狀態：'+str(data.get('status') or actual.get('status') or '回執未提供'))
            lines.append('本輪綁定任務：'+bound['mission_id']+'；啟動前讀回 revision：'+bound['revision'])
            lines.append('實際 parameters：'+json.dumps(actual.get('parameters'), ensure_ascii=False))
            lines.append('實際 warp／timeout：'+str(actual.get('warp'))+'／'+str(actual.get('timeout')))
        else:
            lines.append('啟動未取得成功回執：'+str(result.get('error') or data.get('error') or service.get('error') or payload.get('error') or '請查看原始回執'))
    else:
        lines.append('沒有本輪 experiment_start 回執，不能宣稱已啟動。')
        if rows:
            lines.append('最後紀錄：'+str(rows[-1].get('op'))+'；觀測時間：'+str(rows[-1].get('observed_at')))
    job['model_reply'] = job.get('reply')
    job['reply'] = '\n'.join(lines)
    job['tool_summary'] = job['reply']
    job['single_reply_revision'] = REVISION
