"""Typed, finite backend capabilities; no natural-language keyword authorization."""
import copy
import datetime as dt
import json
import math
import re

REVISION = 'chat_semantic_v1'
PLANNER = 'moos-mission-planner'
RUNTIME = 'moos-runtime-control'
OPTIMIZE = 'moos-optimization'
LOG = 'moos-log-analysis'
ASSISTANT = 'moos-assistant'
# Fields are allowed/required. Backend policies remain authoritative for values.
CAPS = {}

def cap(action, skill, write=False, fields=(), required=(), backend='router'):
    CAPS[action] = {'skill': skill, 'write': write, 'fields': set(fields),
                    'required': set(required), 'backend': backend}

for action in ('get_status','get_guard_status','experiment_status','viewer_status','fleet_status'):
    cap(action,RUNTIME)
for action in ('get_best','autopilot_status'):
    cap(action,OPTIMIZE)
cap('list_missions',PLANNER);cap('get_mission',PLANNER,fields=('mission_id',))
cap('fleet_list',PLANNER)
cap('fleet_get',PLANNER,fields=('fleet_dir',),required=('fleet_dir',))
cap('fleet_preview',PLANNER,fields=('plan',),required=('plan',))
cap('fleet_create',PLANNER,True,('plan',),('plan',))
cap('create_mission',PLANNER,True,('mission_id','label','waypoints','return_point'),('mission_id','waypoints','return_point'))
cap('select_mission',PLANNER,True,('mission_id',),('mission_id',))
cap('get_parameter_policy',OPTIMIZE);cap('get_current_parameters',OPTIMIZE)
cap('optimization_status',OPTIMIZE,backend='optimization')
cap('validate_parameters',OPTIMIZE,fields=('parameters',),required=('parameters',))
cap('prepare_parameters',OPTIMIZE,True,('parameters',),('parameters',))
for action in ('optimizer_start','optimizer_resume'):
    cap(action,OPTIMIZE,True,('max_candidates','warp','timeout'))
for action in ('optimizer_pause','optimizer_stop','autopilot_pause','autopilot_resume','autopilot_stop'):
    cap(action,OPTIMIZE,True)
cap('autopilot_start',OPTIMIZE,True,('max_cycles',))
for action in ('viewer_start','viewer_restart','viewer_stop','experiment_stop','recover'):
    cap(action,RUNTIME,True)
cap('emergency_stop',RUNTIME,True,('confirmation',),('confirmation',))
for action in ('experiment_start','repeat_start'):
    cap(action,RUNTIME,True,('parameters','warp','timeout','repeats','max_failures','min_repeats'),('parameters','warp','timeout'))
cap('fleet_start',RUNTIME,True,('fleet_dir','timeout','viewer'),('fleet_dir','timeout','viewer'))
cap('fleet_stop',RUNTIME,True,('job_id',),('job_id',))
cap('get_log_datasets',LOG)
for action in ('get_log_summary','get_log_quality','get_log_contacts'):
    cap(action,LOG,fields=('dataset','community','recording_group','contact','limit'),required=('dataset',))
cap('analyze_experiment_logs',LOG,True)
cap('usv_query',LOG,True,('start','end','vessel','scope'),('start','end'),backend='usv')
cap('usv_status',LOG,fields=('job',),backend='usv')


def catalog():
    return {name:{'skill':v['skill'],'write':v['write'],'fields':sorted(v['fields']),
                  'required':sorted(v['required'])} for name,v in CAPS.items()}


def parse_document(text):
    # Tolerate one fenced/prefixed document; never treat prose promises as a plan.
    text=text.strip()
    decoder=json.JSONDecoder();offset=0;candidates=[]
    while True:
        position=text.find('{',offset)
        if position<0:break
        try:
            value,length=decoder.raw_decode(text[position:]);offset=position+length
        except ValueError:
            offset=position+1;continue
        if isinstance(value,dict) and ('kind' in value or 'approved' in value):candidates.append(value)
    if len(candidates)!=1:raise ValueError('模型須提供唯一完整的操作或核對JSON，準備文字不代表執行')
    return candidates[0]


def _reference(value, previous):
    if isinstance(value,dict):
        if '$ref' in value:
            if set(value)-{'$ref','match','field'}:raise ValueError('不支援的引用欄位')
            ref=value['$ref']
            if not isinstance(ref,str) or not re.fullmatch(r'[a-z][a-z0-9_]*(?:\.[a-zA-Z0-9_]+)*',ref):
                raise ValueError('引用必須為先前step的JSON欄位路徑')
            if ref.split('.')[0] not in previous:raise ValueError('引用尚未執行或不存在的step')
            if 'match' in value and (not isinstance(value['match'],dict) or not value['match']):
                raise ValueError('match必須為非空篩選物件')
            return
        for child in value.values():_reference(child,previous)
    elif isinstance(value,list):
        for child in value:_reference(child,previous)
    elif isinstance(value,float) and not math.isfinite(value):raise ValueError('數值必須有限')


def validate_plan(document,requested='auto'):
    if requested not in {'auto','read_only','preview_only','create_only'}:raise ValueError('不支援的execution_scope')
    if set(document)-{'kind','reply','summary','steps'}:raise ValueError('操作計畫包含未知欄位')
    if document.get('kind') not in {'chat','clarify','task'}:raise ValueError('kind必須為chat/clarify/task')
    steps=document.get('steps',[])
    if not isinstance(steps,list) or len(steps)>16:raise ValueError('steps上限16個')
    if (document['kind']=='task') != bool(steps):raise ValueError('task須包含操作；聊天或追問不可夾帶操作')
    reply=document.get('reply','')
    if not isinstance(reply,str) or len(reply)>12000:raise ValueError('reply格式不符')
    if not steps and not reply.strip():raise ValueError('聊天或追問缺少回覆')
    previous=set();compiled=[]
    for step in steps:
        if not isinstance(step,dict) or set(step)-{'id','action','arguments'}:raise ValueError('step欄位錯誤')
        sid=step.get('id');action=step.get('action');args=step.get('arguments',{})
        if not isinstance(sid,str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,19}',sid) or sid in previous:
            raise ValueError('step id格式錯誤或重複')
        if action not in CAPS:raise ValueError('後端未提供操作：'+str(action))
        spec=CAPS[action]
        if not isinstance(args,dict) or set(args)-spec['fields'] or spec['required']-set(args):
            raise ValueError('操作欄位錯誤：'+action)
        if requested in {'read_only','preview_only'} and spec['write']:raise ValueError('API明確限定唯讀，不能執行寫入')
        if requested=='create_only' and spec['write'] and action not in {'create_mission','fleet_create'}:
            raise ValueError('API明確限定只建立，不能執行其他修改')
        _reference(args,previous)
        if action=='emergency_stop' and args.get('confirmation')!='EMERGENCY_STOP':raise ValueError('緊急停止缺少既有確認欄位')
        if action in {'usv_query','usv_status'}:_validate_usv(args,action)
        compiled.append(copy.deepcopy(step));previous.add(sid)
        # Always verify newly created configurations from this exact creation receipt.
        if action in {'fleet_create','create_mission'}:
            vid='verify_'+sid
            if vid in previous or any(s.get('id')==vid for s in steps):raise ValueError('保留的自動核對step id衝突')
            key='fleet_dir' if action=='fleet_create' else 'mission_id'
            compiled.append({'id':vid,'action':'fleet_get' if action=='fleet_create' else 'get_mission',
                             'arguments':{key:{'$ref':sid+'.data.'+key}},'verify_of':sid})
            previous.add(vid)
        elif action=='usv_query':
            vid='status_'+sid
            if vid in previous or any(s.get('id')==vid for s in steps):raise ValueError('保留的狀態step id衝突')
            compiled.append({'id':vid,'action':'usv_status','arguments':{'job':{'$ref':sid+'.data.job_id'}},'status_of':sid})
            previous.add(vid)
    result=copy.deepcopy(document);result['steps']=compiled
    result['skills']=sorted({ASSISTANT}|{CAPS[s['action']]['skill'] for s in compiled})
    if len(json.dumps(result,ensure_ascii=False))>24000:
        raise ValueError('操作計畫超過核對預算，請將需求分段；不會以截斷計畫授權')
    return result


def _validate_usv(args,action):
    if action=='usv_query':
        dates=[]
        for key in ('start','end'):
            if not isinstance(args.get(key),str):raise ValueError('日期必須為明確YYYY-MM-DD字串')
            dates.append(dt.date.fromisoformat(args[key]))
        if dates[1]<dates[0]:raise ValueError('日期範圍反向')
        if args.get('scope','deployed_nonmanual') not in {'deployed_nonmanual','all_observed'}:raise ValueError('USV scope不支援')
        if 'vessel' in args and not re.fullmatch(r'[a-z0-9_-]{1,40}',str(args['vessel'])):raise ValueError('船名不符')
    elif 'job' in args and not isinstance(args['job'],dict) and not re.fullmatch(r'\d{8}-\d{6}-[0-9a-f]{8}',str(args['job'])):
        raise ValueError('USV job id不符')


def resolve(value,results):
    if isinstance(value,dict):
        if '$ref' in value:
            parts=value['$ref'].split('.');current=results[parts[0]]
            for key in parts[1:]:current=current[int(key)] if isinstance(current,list) else current[key]
            if 'match' in value:
                if not isinstance(current,list):raise ValueError('match只能篩選清單')
                def matches(row):
                    for key,expected in value['match'].items():
                        actual=row.get(key)
                        if isinstance(expected,dict) and set(expected)=={'contains'}:
                            if not isinstance(actual,str) or expected['contains'] not in actual:return False
                        elif actual!=expected:return False
                    return True
                found=[row for row in current if isinstance(row,dict) and matches(row)]
                if len(found)!=1:raise ValueError('查詢目標不唯一或不存在，請釐清；不自行改用舊任務')
                current=found[0]
            if 'field' in value:current=current[value['field']]
            return copy.deepcopy(current)
        return {key:resolve(child,results) for key,child in value.items()}
    if isinstance(value,list):return [resolve(child,results) for child in value]
    return copy.deepcopy(value)


def verify_created(creator,created,got):
    if not got.get('ok') or not created.get('ok'):return False
    data=got.get('data') or {};before=created.get('data') or {}
    if creator['action']=='fleet_create':
        from fleet_catalog import normalize,describe
        expected=describe(normalize(creator['arguments']['plan']))
        keys=('name','start','waypoints','return_point','speed','return_speed','heading','color')
        shape=lambda doc:{'fleet_id':doc.get('fleet_id'),'warp':doc.get('warp'),
                          'boats':[{k:b.get(k) for k in keys} for b in doc.get('boats',[])]}
        return (shape(expected)==shape(data)==shape(before) and
                isinstance(before.get('fleet_dir'),str) and data.get('fleet_dir')==before['fleet_dir'])
    try:
        coords=lambda value:[[float(v) for v in p.split(',')] for p in value.split(':')]
        args=creator['arguments']
        return (data.get('mission_id')==before.get('mission_id')==args['mission_id'] and
                data.get('revision')==before.get('revision') and
                coords(data['waypoints'])==coords(args['waypoints']) and
                coords(data['return_point'])==coords(args['return_point']))
    except (KeyError,TypeError,ValueError):return False


def compact(value,limit=14000):
    text=json.dumps(value,ensure_ascii=False)
    return text if len(text)<=limit else text[:limit]+'…（摘要截斷，完整回執已保存）'
