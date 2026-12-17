"""Native Agent integration. No host-generated plans, model reviewer or action dispatcher.

The Agent owns tool choice and sequencing. This module only supplies compact context,
structured permission ceilings for the controlled API and passive receipt observations.
It is not an OS sandbox and does not add MOOS capabilities.
"""
import hashlib
import json
from pathlib import Path
import re

REVISION = 'native_agent_v1'
SESSION_PREFIX = 'moos-native-v1-'


def classify(message, requested='auto'):
    """Compatibility entry point. Validate input and apply only a structured ceiling."""
    from chat_action_scope import REVISION as SCOPE_REVISION, MODES
    if not isinstance(message, str) or not message.strip():
        raise ValueError('缺少本輪使用者原文')
    if not isinstance(requested, str) or requested not in MODES:
        raise ValueError('execution_scope 不支援')
    return {'revision': SCOPE_REVISION, 'native_agent_revision': REVISION,
            'native_autonomy_revision': 'native_autonomy_v1',
            'mode': 'existing_policy' if requested == 'auto' else requested,
            'restrictions': {}, 'forbidden_actions': [],
            'expected_mission_id': None, 'expected_fleet_id': None,
            'ambiguous_identity': False, 'message_sha256': hashlib.sha256(message.encode()).hexdigest()}


def guide(job):
    mode = (job.get('action_scope') or {}).get('mode')
    return ('\n【對話與工具使用】\n'
            '直接理解使用者的目的、限制及上下文，由你決定直接回答、追問、讀取哪些 Skills，或使用哪些工具和順序。'
            '可以用普通文字追問，也可以使用已提供的原生問題工具。缺少重要資訊或操作授權時才釐清；內部讀取指引不需請示。'
            '引用、假設、否定、討論和歷史紀錄不構成操作授權。使用者明確要求或委託執行，且條件充分時，才可做相應的狀態變更。'
            '授權可以用自然語言及跨輪回答表達，不需要特定用詞。回覆前根據工具回執核對識別、航點、方向、單位、速度及終止條件；'
            '若不符，判斷是否能在同一輪安全修正唯讀請求，或如實回報／追問。工具返回 ok 不等同規格正確，也不等同任務完成。'
            '需要當下狀態時自行查詢；歷史回執只提供資料。確定要執行時使用既有受控工具，遵守欄位校驗、資源鎖與執行前檢查。'
            '預覽、建立、啟動與完成是不同結果；預覽不需寫入。注意 API 操作可能同時啟動 Viewer 等副作用。'
            '未知結果先查狀態，不重送修改。不要透過 shell 直接改設定、啟動程序或改識別碼來繞過受控工具。'
            '需要呼叫工具時提供工具所需的結構化參數，不必向主機輸出額外的計畫。'
            '\n本輪 request_id 前綴：'+job['job_id']+'；各步驟使用不同後綴。'
            '\n後端結構化權限上限：'+str(mode)+'。這是上限，不是授權；仍須遵守使用者原意。\n')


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
