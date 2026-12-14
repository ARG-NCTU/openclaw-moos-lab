"""Bounded native Agent follow-through for an unnecessary permission-to-read pause.

No module routing, plans, dispatch, mutation retries, or reopening of closed turns.
A continuation is possible only in a readonly native turn, before any tool attempt,
with positively anchored native history and no pending user question.
"""
import json
import os
from pathlib import Path
import re

REVISION='native_followthrough_v1'
NORMAL_STOPS={'stop','end_turn'}
TOOL_TYPES={'toolCall','tool_call','tool_use','functionCall','function_call'}
TOOL_ROLES={'tool','toolResult','tool_result','function'}
SAFE_TYPES={'text','thinking','redacted_thinking'}


def footer(root,job):
    if not (job.get('action_scope') or {}).get('native_agent_revision'):return ''
    return ('\n【模組讀取與執行規則】\n'
            '你可以立即使用現有原生工具讀取本機已登錄的工作指引。'
            'skill_read 是唯讀指引載入，不是建立或啟動；不需要再問「請讓我讀取模組」。'
            '請自行從五個模組選擇需要的指引，優先透過 '+str(Path(root)/'dashboard/moos_chat_tool.py')+
            ' 的 op=skill_read 載入，這樣會保留本輪模組讀取紀錄。'
            '載入後依使用者原文、工具規格與本輪範圍繼續。'
            '若只是要宣告「我先讀取指引」，請把這一步實際做完，不要在宣告後結束。'
            '缺少必要的任務資訊才追問；真正的工具審批、權限錯誤或使用者限制仍須遵守，不能自行繞過。'
            '最終回答使用自然語言；座標沿用任務 local frame 公尺，不自行改成 lat/lon。\n')


def read_pause(reply):
    if not isinstance(reply,str):return False
    text=re.sub(r'\s+',' ',reply)
    # Recognise the Agent's own stated intention only; do not classify the user's task.
    return re.search(r'(?:請讓我|請允許我|讓我|我先|我將|我會|是否可以|may i|allow me|let me|i will|i\x27ll).{0,28}(?:讀取|閱讀|載入|read|load).{0,90}(?:模組|指引|skill|planner|runtime|optimization|log.analysis)',text,re.I) is not None


def message_text(message):
    content=message.get('content')
    if isinstance(content,str):return content
    if not isinstance(content,list):return None
    pieces=[]
    for item in content:
        if not isinstance(item,dict):return None
        kind=item.get('type')
        if kind=='text' and isinstance(item.get('text'),str):pieces.append(item['text'])
        elif kind not in {'thinking','redacted_thinking'}:return None
    return '\n'.join(pieces)


def inspect_history(history,prompt,reply):
    """Fail closed unless the latest user prompt and final answer match this invocation."""
    if not isinstance(history,dict) or not isinstance(history.get('messages'),list):
        return {'verified':False,'reason':'history_format_unknown'}
    rows=history['messages']
    users=[i for i,m in enumerate(rows) if isinstance(m,dict) and m.get('role')=='user']
    if not users or (message_text(rows[users[-1]]) or '').strip()!=prompt.strip():
        return {'verified':False,'reason':'current_prompt_not_anchored'}
    span=rows[users[-1]+1:]
    if not span or not isinstance(span[-1],dict) or span[-1].get('role')!='assistant':
        return {'verified':False,'reason':'terminal_assistant_missing'}
    if (message_text(span[-1]) or '').strip()!=reply.strip():
        return {'verified':False,'reason':'terminal_reply_not_anchored'}
    for message in span:
        if not isinstance(message,dict):return {'verified':False,'reason':'unknown_message'}
        role=message.get('role')
        if role in TOOL_ROLES:return {'verified':False,'reason':'native_tool_attempt_observed'}
        if role!='assistant':return {'verified':False,'reason':'unexpected_message_role'}
        if message.get('tool_calls') or message.get('function_call') or message.get('stopReason') in {'toolUse','tool_use','tool_calls'}:
            return {'verified':False,'reason':'native_tool_attempt_observed'}
        content=message.get('content')
        if isinstance(content,list):
            for item in content:
                if not isinstance(item,dict):return {'verified':False,'reason':'unknown_content'}
                if item.get('type') in TOOL_TYPES:return {'verified':False,'reason':'native_tool_attempt_observed'}
                if item.get('type') not in SAFE_TYPES:return {'verified':False,'reason':'unknown_content_type'}
        elif not isinstance(content,str):return {'verified':False,'reason':'unknown_content'}
    return {'verified':True,'reason':'anchored_history_no_tool_attempts','assistant_messages':len(span)}


def decide(root,job,packet,prompt,rpc):
    """Only a read-only model continuation; this function executes no MOOS action."""
    decision={'revision':REVISION,'continue':False,'model_chooses_tools':True,'mutation_replay':False}
    def stop(reason):return dict(decision,reason=reason)
    scope=job.get('action_scope') or {}
    if not scope.get('native_agent_revision'):return stop('legacy_turn')
    if scope.get('mode') not in {'read_only','preview_only'}:return stop('not_readonly')
    if job.get('followthrough_count',0)>=1:return stop('continuation_limit')
    if packet.get('incomplete') or packet.get('truncated') or packet.get('question_failed'):
        return stop('incomplete_or_question_transport')
    if not NORMAL_STOPS.intersection(packet.get('stop_reasons') or []):return stop('normal_stop_not_confirmed')
    if not read_pause(packet.get('reply')):return stop('not_a_module_read_pause')
    turn=job['job_id'];directory=Path(root)/'dashboard/logs/chat_scopes'
    phase='scope'
    try:
        current=json.loads((directory/(turn+'.json')).read_text())
        if (current.get('turn_id')!=turn or current.get('state')!='active'
                or current.get('mode') not in {'read_only','preview_only'}):return stop('scope_not_active_readonly')
        active=json.loads((directory/'active.json').read_text())
        if active.get('turn_id')!=turn:return stop('scope_not_active_readonly')
        from chat_bridge import evidence
        if evidence(turn):return stop('controlled_tool_attempt_observed')
        from moos_skill_catalog import usage
        if any(row.get('skill')!='moos-assistant' for row in usage(turn_id=turn,limit=100)['reads']):
            return stop('specialist_already_read')
        session=job['agent_session_key'];agent=os.environ.get('MOOS_CHAT_AGENT','main')
        full='agent:'+agent+':'+session
        phase='question_list'
        pending=rpc('question.list',{}).get('questions')
        if not isinstance(pending,list):return stop('question_state_unknown')
        if any(isinstance(q,dict) and q.get('status')=='pending' and q.get('sessionKey') in {session,full}
               and q.get('agentId') in (None,agent) for q in pending):return stop('pending_user_question')
        phase='native_history'
        trace=inspect_history(rpc('chat.history',{'sessionKey':full,'limit':60}),prompt,packet['reply'])
        decision['native_history_check']=trace
        if not trace['verified']:return dict(decision,reason=trace['reason'])
    except Exception as exc:
        # Diagnostic text deliberately excludes CLI output or other sessions' contents.
        return dict(stop('read_evidence_unavailable'),evidence_phase=phase,error_type=type(exc).__name__)
    return dict(decision,**{'continue':True,'reason':'verified_read_pause'})


def continuation_message(root,job):
    return ('【同一任務的唯讀續做；不是新任務或額外授權】\n'
            '上一則回覆停在請示讀取工作指引。讀取已登錄模組已在本輪唯讀範圍內，請實際使用可用工具完成你表示要做的讀取，'
            '由你選擇需要的模組與後續唯讀工具。不要只再說「我先讀取」；也不要要求使用者再准許這個內部唯讀步驟。'
            '本輪仍然禁止建立、啟動、切換、參數修改或 Viewer 操作；不得使用其他識別碼繞過限制。'
            '若出現真正的工具錯誤或缺少必要資訊，回報或追問。只在真實工具回執支持時宣稱驗證成功。\n'
            '原使用者訊息（沿用原意，不增加權限）：\n'+job['user_message']+
            '\n本輪 request_id 前綴仍為 '+job['job_id']+'，工具操作由你自行選擇。'+footer(root,job))
