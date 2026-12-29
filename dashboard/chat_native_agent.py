"""Native Agent integration. No host-generated plans, model reviewer or action dispatcher.

The Agent owns tool choice and sequencing. This module only supplies compact context,
structured permission ceilings for the controlled API and passive receipt observations.
It is not an OS sandbox and does not add MOOS capabilities.
"""
import hashlib
import json
from pathlib import Path
import re
import shlex

REVISION = 'native_agent_v1'
SESSION_PREFIX = 'moos-native-v1-'
READ_INDEX_REVISION = 'native_read_index_v1'
READ_RECEIPTS_REVISION = 'native_read_receipts_v1'
READ_BUNDLE_REVISION = 'native_read_bundle_v1'
PREVIEW_FIELDS_REVISION = 'native_preview_fields_v1'
EXPLICIT_STARTS_REVISION = 'native_explicit_starts_v1'
STRUCTURED_GEOMETRY_REVISION = 'structured_geometry_v1'


def classify(message, requested='auto'):
    """Compatibility entry point. Validate input and apply only a structured ceiling."""
    from chat_action_scope import REVISION as SCOPE_REVISION, MODES
    if not isinstance(message, str) or not message.strip():
        raise ValueError('缺少本輪使用者原文')
    if not isinstance(requested, str) or requested not in MODES:
        raise ValueError('execution_scope 不支援')
    return {'revision': SCOPE_REVISION, 'native_agent_revision': REVISION,
            'native_autonomy_revision': 'native_autonomy_v1',
            'native_read_index_revision': READ_INDEX_REVISION,
            'native_preview_fields_revision': PREVIEW_FIELDS_REVISION,
            'native_read_receipts_revision': READ_RECEIPTS_REVISION,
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


def read_tool_index(root, turn_id):
    """Unconditional reference data for native turns; never dispatches a tool."""
    entry = shlex.join(['python3', str(Path(root) / 'dashboard/moos_chat_tool.py')])
    status = json.dumps({'op':'fleet_status', 'request_id':turn_id+'-status'})
    return (
        '\n【常用唯讀工具：可直接呼叫】\n'
        '本節列出的唯讀操作已附必要欄位；可直接使用，無須先 skill_read。其他操作仍可按需查專門指引。\n'
        f'以現有 exec 呼叫 {entry}，傳入一個 JSON object 作為參數。\n'
        f'查目前的多船工作：{entry} {shlex.quote(status)}\n'
        'fleet_status 不接受 fleet_id；由回執判斷目前運作的任務，別把新計畫 ID 當成已有工作。\n'
        '預覽新計畫：op=fleet_preview，request_id=' + turn_id + '-preview，plan 為 JSON object。\n'
        'plan 包含 fleet_id、warp，以及 triangle 或 boats 二擇一。'
        '三角形有逐船起點時，使用 triangle.starts：將原始座標按船名順序直接抄入，不換算船間距，也不手算頂點。'
        'triangle 支援 names（船名陣列）、starts（各船 [x,y] 的陣列）、width、height、speed、return_speed；'
        'starts 長度決定船數，count 可省略；若提供 count 必須與長度相同。starts 與 origin/spacing 不可混用。'
        '後端負責從每船自己的起點展開向東的底邊、南側置中的頂點，閉合回到原起點，返航點也設為該起點。'
        'width 是東西寬度，height 是往南的正深度；座標與尺寸為公尺，x 東、y 北，速度 m/s。'
        '只有需求本來就以原點與固定間隔表達時，才用既有 triangle.count、origin、spacing 格式；spacing 是相鄰船起點的差，不是航線尺寸。'
        '其他形狀、方位、頂點或返航要求，使用 boats 物件陣列；每船欄位為 name、start [x,y]、waypoints [[x,y],...]、return_point [x,y]、speed、return_speed。'
        '不要用既有任務、範例或預設尺寸代替使用者指定值。'
        '原生 Agent 預覽時，triangle 或每艘 boats 都必須明確帶 speed（巡航）和 return_speed（返航）。'
        '使用者已指定時，逐一照原數值填入；只有使用者沒有指定且允許採用預設時，才可明填預設 1.2 / 2.0 m/s 並說明。'
        '如工具報缺欄位，依原規格補齊後用新的 request_id 再試唯讀操作；必要資訊不足才追問。'
        '回執中的每艘船速度也要核對。預覽不建立、不啟動。\n'
        '若同一請求需要先查現況再預覽新計畫，可一次呼叫 op=fleet_status_then_preview，'
        '帶本輪 request_id（如 ' + turn_id + '-bundle）及相同的 plan。'
        '工具會先查 fleet_status，成功才執行 fleet_preview；依 status 與 preview 兩段回執分別回報。'
        '單純查詢或單純預覽仍用各自原有工具。\n'
        '要求實際查詢或預覽且資料足夠時，在本輪呼叫合適工具並核對回執，再用使用者的語言交付結果。'
        '複合請求只完成第一步時，若資料足夠就繼續呼叫其餘所需的唯讀工具；查到上一個任務不會完成新計畫的預覽。'
        '只能用本輪工具實際回傳且 request_id 對得上的回執宣稱已執行；歷史任務、範例或自己推算的航點不是本輪預覽回執。'
        '逐船用名稱比對回執的 start、航點及速度與使用者指定的原始規格，不能只和自己送出的 plan 比對；ok=true 僅表示工具接受。發現可直接修正的唯讀參數錯誤時，先在同一回合以新的 request_id 呼叫正確參數，再報告結果。'
        '若最後仍無回執或結果不符，明說哪一步未完成，不能宣稱已預覽成功；有必要缺欄位才追問。'
        '此索引不指定本輪要做什麼，純討論可直接回答。\n'
    )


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
