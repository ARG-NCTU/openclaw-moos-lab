"""Read-only task guidance: preload specialist instructions and bounded requests.

Never starts, creates, selects, or changes a mission. Authorizations remain in Scope.
Natural-language extraction is deliberately limited to complete, explicit templates.
"""
import json
import math
from pathlib import Path
import re
import shlex
import unicodedata
import uuid

REVISION = 'chat_task_guidance_v1'
NUMBER = r'(-?\d+(?:\.\d+)?)'


def _one(text, pattern):
    matches = re.findall(pattern, text, re.I)
    if len(matches) != 1:
        return None
    value = float(matches[0])
    return value if math.isfinite(value) else None


def triangle_plan(message, fleet_id):
    """A complete equally spaced, named, south-facing triangle preview template."""
    text = unicodedata.normalize('NFKC', message).casefold()
    if '三角形' not in text or re.search(r'(?:往|向)北', text):
        return None
    if re.search(r'(?:往|向)西[^\n。]{0,30}(?:接著|然後|再)(?:往|向)?南', text):
        return None  # Explicitly separate legs conflict with this triangle template.
    counts = re.findall(r'([一二三四五六七八九十]|\d+)\s*艘', text)
    if len(counts) != 1:
        return None
    numerals = {word: value for value, word in enumerate('一二三四五六七八九十', 1)}
    count = numerals.get(counts[0]) if not counts[0].isdigit() else int(counts[0])
    if not count or not 2 <= count <= 64:
        return None
    names_line = re.findall(r'船名\s*(?:是|為|[:=])\s*([^\n。]+)', text)
    if len(names_line) != 1:
        return None
    names = re.findall(r'\b[a-z][a-z0-9_]{0,23}\b', names_line[0])
    points = re.findall(r'[\[(]\s*'+NUMBER+r'\s*,\s*'+NUMBER+r'\s*[\])]', text)
    if len(names) != count or len(set(names)) != count or len(points) != count:
        return None
    starts = [[float(x), float(y)] for x, y in points]
    if not all(math.isfinite(v) for point in starts for v in point):
        return None
    spacing = [starts[1][i]-starts[0][i] for i in (0, 1)]
    if spacing == [0, 0] or any(not math.isclose(point[k], starts[0][k]+i*spacing[k], abs_tol=1e-9, rel_tol=0)
                              for i, point in enumerate(starts) for k in (0, 1)):
        return None
    width = _one(text, r'(?:寬度|寬)\s*(?:為|是|[:=])?\s*'+NUMBER)
    east = _one(text, r'(?:往|向)東\s*(?:航行|移動)?\s*'+NUMBER)
    west = _one(text, r'(?:往|向)西\s*(?:航行|移動)?\s*'+NUMBER)
    height = _one(text, r'(?:高度|高)\s*(?:為|是|[:=])?\s*'+NUMBER)
    south = _one(text, r'(?:往|向)南\s*(?:航行|移動)?\s*'+NUMBER)
    width = width if width is not None else east
    height = height if height is not None else south
    if (width is None or height is None or width <= 0 or height <= 0 or
            (east is not None and not math.isclose(width, east, abs_tol=1e-9)) or
            (south is not None and not math.isclose(height, south, abs_tol=1e-9)) or
            (west is not None and not math.isclose(west, width/2, abs_tol=1e-9))):
        return None
    speed = _one(text, r'巡航速度\s*(?:為|是|[:=])?\s*'+NUMBER+r'\s*m\s*/\s*s')
    home_speed = _one(text, r'返航速度\s*(?:為|是|[:=])?\s*'+NUMBER+r'\s*m\s*/\s*s')
    warp = _one(text, r'時間倍率\s*(?:為|是|[:=])?\s*'+NUMBER)
    if (speed is None or home_speed is None or speed <= 0 or home_speed <= 0 or warp is None or
            not warp.is_integer() or not 1 <= warp <= 100 or
            not re.search(r'(?:返回|回到)[^\n。]{0,20}起點', text)):
        return None
    return {'fleet_id': fleet_id, 'warp': int(warp), 'triangle': {
        'count': count, 'names': names, 'origin': starts[0], 'spacing': spacing,
        'width': width, 'height': height, 'speed': speed, 'return_speed': home_speed}}


def detect(message, policy):
    # These tasks only tighten existing read/preview turns. They never grant a write.
    if policy.get('mode') not in {'read_only', 'preview_only'} or policy.get('ambiguous_identity'):
        return None
    text = unicodedata.normalize('NFKC', message).casefold()
    fleet_id = policy.get('expected_fleet_id')
    if fleet_id and re.search(r'預覽|preview', text) and re.search(r'艘|船|fleet', text):
        plan = triangle_plan(message, fleet_id)
        if plan or re.search(r'新[^\n。]{0,12}(?:任務|計畫|規劃)|船名\s*(?:是|為|[:=])', text):
            return {'kind': 'fleet_preview', 'skill': 'moos-mission-planner',
                    'fleet_id': fleet_id, 'plan': plan}
    controller_query = re.search(r'最佳化|優化|optimizer|autopilot|參數搜尋', text) and re.search(r'最佳|best|狀態|是否|有沒有|在跑|目前', text)
    mission_best = re.search(r'目前|當前|選定|這個任務', text) and re.search(r'最佳參數|最佳結果|最佳紀錄|\bbest\b', text)
    if controller_query or mission_best:
        return {'kind': 'optimization_read', 'skill': 'moos-optimization'}
    return None


def check_request(root, request, action):
    from chat_single_start import policy_for
    policy = policy_for(root, request)
    task = (policy or {}).get('task_guidance') or {}
    if task.get('kind') != 'fleet_preview':
        return
    if action == 'fleet_get':
        raise ValueError('chat_scope_denied：本輪是新計畫預覽，不讀取舊 fleet 代替；請直接 fleet_preview，預覽不需要先建立')
    if action != 'fleet_preview':
        return
    plan = request.get('plan')
    if not isinstance(plan, dict) or plan.get('fleet_id') != task['fleet_id']:
        raise ValueError('chat_scope_denied：預覽 fleet_id 與本輪指定目標不符')
    expected = task.get('plan')
    if not expected:
        return
    from fleet_catalog import normalize
    def comparable(value):
        doc = normalize(value)
        def numbers(item):
            if isinstance(item, list):
                return [numbers(v) for v in item]
            if isinstance(item, dict):
                return {k: numbers(v) for k, v in item.items()}
            return round(item, 9) if type(item) is float else item
        return numbers({'fleet_id': doc['fleet_id'], 'warp': doc['warp'], 'boats': [
            {k: boat[k] for k in ('name', 'start', 'waypoints', 'return_point', 'speed', 'return_speed')}
            for boat in doc['boats']]})
    if comparable(plan) != comparable(expected):
        raise ValueError('chat_scope_denied：預覽的船數、航點、速度或倍率與本輪完整需求不一致；不能換成舊範例')


def guide(root, job):
    task = (job.get('action_scope') or {}).get('task_guidance')
    if not task:
        return ''
    from moos_skill_catalog import read_skill
    from chat_action_scope import _atomic
    loaded = read_skill({'op': 'skill_read', 'skill': task['skill'], 'request_id': job['job_id']+'-preload'})
    doc = loaded['instructions']+'\n'+ '\n'.join(loaded.get('references', {}).values())
    doc = doc.replace('__LAB_ROOT__', str(root))
    _atomic(Path(root)/'dashboard/logs/chat_task_guidance'/(job['job_id']+'.json'), {
        'revision': REVISION, 'turn_id': job['job_id'], 'task': task,
        'skill': loaded['skill'], 'content_sha256': loaded['content_sha256'],
        'loaded_by': 'dashboard_request_preparation', 'mission_operation_executed': False})
    command = None
    if task['kind'] == 'fleet_preview':
        notes = ('本輪只預覽一份新計畫。fleet_preview直接接受plan，不需要先存在fleet_id，'
                 '不先fleet_list/fleet_get，也不建立。'
                 '航點由既有後端triangle幾何驗證器產生，使用回執回答，不能把舊fleet當成新預覽。')
        if task.get('plan'):
            notes += '本輪模板的向西與向南位移合成同一個第三頂點，不另插入只向西移動的中間點。'
            from fleet_catalog import normalize
            try:
                normalize(task['plan'])  # Pure existing backend validation, no mission files.
            except (ValueError, TypeError, KeyError) as exc:
                notes += ('輸入未通過既有後端驗證：'+str(exc)+
                          '。請回報此錯誤並請使用者修正；不能自行更名或更換參數。')
                if not re.fullmatch(r'[a-z][a-z0-9_]{0,23}', task['fleet_id']):
                    notes += 'fleet_id目前須為小寫字母開頭的英數或底線，最長24字元。'
            else:
                command = {'op': 'fleet_preview', 'request_id': job['job_id']+'-preview', 'plan': task['plan']}
        else:
            notes += '此輸入未能匹配完整幾何模板；請依已提供的明確航點組plan；資訊不完整或有歧義就追問，不猜尺寸或套舊任務。'
    else:
        notes = ('本輪只查詢目前選定任務。請使用下列optimization_status，一次取得目前任務、'
                 '該任務的get_best與控制器狀態；available=false就明確說該任務沒有可用最佳紀錄。'
                 '不要將全域歷史best套到目前任務。tested_candidates屬optimizer_session；'
                 'successful_runs屬mission_best；completed_cycles屬Autopilot，未確認對應時不能互相推算。'
                 '已確認最佳紀錄不代表證明全域最優。')
        command = {'op': 'optimization_status', 'request_id': job['job_id']+'-inspect'}
    text = ('\n【本輪專門指引已由Dashboard按需載入並記錄：'+REVISION+'】\n'+doc+
            '\n【本輪具體受控查詢】\n'+notes)
    if command:
        text += ('\n下列為本輪完整唯讀命令，直接呼叫一次，不需重複讀相同指引或猜測目錄。'
                 '工具失敗就回報實際錯誤；成功後以10行內摘要回答，不展開反覆自問。\npython3 '+
                 shlex.quote(str(Path(root)/'dashboard/moos_chat_tool.py'))+' '+
                 shlex.quote(json.dumps(command, ensure_ascii=False)))
    return text+'\n'


def optimization_status(root, request):
    from action_router import route
    from moos_chat_context import collect
    from chat_single_start import compact_report, policy_for
    from chat_action_scope import _atomic
    suffix = uuid.uuid4().hex[:8]
    rid = request['request_id']
    mission_receipt = route({'action': 'get_mission', 'request_id': rid+'-mission-'+suffix})
    mission = mission_receipt.get('data') or {}
    best_receipt = route({'action': 'get_best', 'request_id': rid+'-best-'+suffix})
    best = best_receipt.get('data') or (best_receipt.get('result') or {}).get('data') or {}
    import mission_service
    stable = (mission.get('mission_id') == mission_service.selected() and
              mission_service.profile(mission['mission_id']).get('revision') == mission.get('revision')) if mission.get('mission_id') else False
    policy = policy_for(root, request) or {}
    expected = policy.get('expected_mission_id')
    if expected and expected != mission.get('mission_id'):
        stable = False
    report = collect()
    optimizer = (((report.get('observations') or {}).get('moos') or {}).get('data') or {}).get('optimizer') or {}
    autopilot = (((report.get('observations') or {}).get('autopilot') or {}).get('data') or {}).get('state') or {}
    result = {'ok': mission_receipt.get('ok') is True and best_receipt.get('ok') is True and stable,
              'op': 'optimization_status', 'revision': REVISION, 'read_only': True, 'request_id': rid,
              'selected_mission': {k: mission[k] for k in ('mission_id', 'revision', 'context') if k in mission},
              'mission_best': best if stable else {'available': False, 'status': 'scope_unconfirmed'},
              'optimizer_session': {k: optimizer[k] for k in ('status', 'session_id', 'tested_candidates', 'error') if k in optimizer},
              'autopilot_state': {k: autopilot[k] for k in ('status', 'completed_cycles', 'current_cycle', 'max_cycles') if k in autopilot},
              'statistics_scope': 'optimizer_session、mission_best、autopilot各有統計範圍；不得推定為同一候選或同一輪實驗',
              'sources': {'mission_request_id': mission_receipt.get('request_id'), 'best_request_id': best_receipt.get('request_id')},
              **compact_report(report)}
    if not result['ok']:
        result['error'] = '任務或最佳結果讀取失敗，或查詢期間選定任務改變；不能確認最佳結果歸屬'
    _atomic(Path(root)/'dashboard/logs/chat_inspections'/(rid+'.json'), {
        'result': result, 'mission_receipt': mission_receipt, 'best_receipt': best_receipt, 'full_report': report})
    return result
