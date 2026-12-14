"""Route -> load actual specialist contracts -> plan -> validate -> review.

All phases are non-executing. This module never calls dispatch or execute.
"""
import json
import re
from pathlib import Path
from chat_semantic_contract import (ASSISTANT,CAPS,PLANNER,RUNTIME,OPTIMIZE,LOG,
                                    catalog,compact,parse_document,validate_plan)

REVISION='semantic_guidance_v1'
MODULES={
    PLANNER:'任務規劃、純預覽、單船/多船航點、建立、版本讀回與選擇。預覽是task及唯讀action，無須任務先存在。',
    RUNTIME:'查目前狀態、工作與鎖、啟動/停止、進度、Viewer、復原。',
    OPTIMIZE:'目前任務最佳結果、參數政策、Optimizer與Autopilot。',
    LOG:'日誌資料集查詢、摘要、品質、既有實驗分析、外部USV日期分析。'}


def model_identity(stdout):
    """Only public model/runtime metadata from OpenClaw; never read credentials."""
    decoder=json.JSONDecoder();offset=0;found={}
    while True:
        index=stdout.find('{',offset)
        if index<0:break
        try:
            item,size=decoder.raw_decode(stdout[index:]);offset=index+size
        except ValueError:
            offset=index+1;continue
        if not isinstance(item,dict):continue
        result=item.get('result',item)
        if not isinstance(result,dict):continue
        agent=(result.get('meta') or {}).get('agentMeta') if isinstance(result.get('meta'),dict) else None
        if isinstance(agent,dict):
            found={k:agent[k] for k in ('provider','model','contextTokens') if k in agent}
    return found


class GuidanceFailure(ValueError):
    def __init__(self,phase,reason):
        self.phase=phase;super().__init__('['+phase+'] '+str(reason))


def _ask(root,job,model,phase,prompt,validator,flow,budget):
    # Exceptions from the model transport (timeout/length/aborted) never retry.
    def invoke(name,payload):
        flow._save(root,job['job_id']+'.phase.json',{'phase':name,'state':'calling_model','backend_operations_dispatched':False})
        try:
            result=model(root,job,name,payload)
        except Exception as exc:
            exc.phase=name
            flow._save(root,job['job_id']+'.'+name+'.failure.json',{
                'phase':name,'error':str(exc),'backend_operations_dispatched':False})
            raise
        flow._save(root,job['job_id']+'.phase.json',{'phase':name,'state':'model_returned','backend_operations_dispatched':False})
        return result
    raw=invoke(phase,prompt)
    for attempt in range(2):
        try:
            return validator(parse_document(raw))
        except (ValueError,KeyError,TypeError) as exc:
            flow._save(root,job['job_id']+'.'+phase+'.invalid'+str(attempt)+'.json',{
                'revision':REVISION,'phase':phase,'error':str(exc),'raw_reply':raw,
                'backend_operations_dispatched':False})
            if attempt or budget['used']>=1:
                raise GuidanceFailure(phase,exc) from exc
            budget['used']+=1
            raw=invoke(phase+'_repair',prompt+
                '\n【尚未執行任何後端操作：一次格式/欄位修正】\n'+str(exc)+
                '\n請依已提供的真實模組與契約重新產生同一需求的JSON。不得改數值、偷換任務、'
                '增加授權、猜欄位或呼叫工具；若原文真的不完整才追問。'
                '\n前次輸出：'+compact(raw,3500))


def _route(value):
    if set(value)-{'kind','modules','scope','summary','reply'}:raise ValueError('路由只接受kind/modules/scope/summary/reply')
    kind=value.get('kind');modules=value.get('modules');scope=value.get('scope')
    if kind not in {'chat','clarify','task'}:raise ValueError('路由kind須為chat/clarify/task')
    if not isinstance(modules,list) or any(name not in MODULES for name in modules) or len(modules)!=len(set(modules)):
        raise ValueError('modules必須是已登錄專門模組名稱的唯一清單')
    if kind=='task':
        if not modules or scope not in {'read_only','create_only','execute'}:
            raise ValueError('狀態查詢與預覽也是task，需列出相關模組與read_only/create_only/execute範圍')
    elif modules or scope not in {'chat','clarify'}:
        raise ValueError('聊天/追問不用專門操作模組；scope須為chat或clarify')
    if not isinstance(value.get('reply',''),str) or not isinstance(value.get('summary',''),str):raise ValueError('summary/reply須為字串')
    if kind!='task' and not value.get('reply','').strip():raise ValueError('聊天/追問需有自然回覆')
    return value


def contracts(modules):
    """Field/type descriptions, never a fixed user sentence or vessel-count recipe."""
    selected={name:spec for name,spec in catalog().items() if spec['skill'] in modules}
    result={'actions':selected}
    if PLANNER in modules:
        result['fleet_plan']={
            'only_top_level_fields':['fleet_id','warp','triangle','boats'],
            'choice':'必須指定triangle或boats其中一種，不能同時指定。不要自創vessel_names/waypoints_per_vessel。',
            'fleet_id':'小寫字母開頭、英數或底線、最長24字元；不擅自改使用者ID。',
            'warp':'數字；fleet builder目前1~20。',
            'triangle':{'count':'整數1~64','names':'與count相同長度的船名陣列',
                'origin':'[x,y]公尺','spacing':'相鄰起點的[x,y]平移向量',
                'width':'正數公尺','height':'正數公尺；第三頂點在南方',
                'speed':'巡航m/s','return_speed':'返航m/s'},
            'boats':'船物件陣列，各船欄位僅name/start/heading/waypoints/return_point/speed/return_speed/color；'
                    'start與return_point為[x,y]，waypoints為[[x,y],...]。',
            'geometry':'triangle對每艘船產生起點→東側頂點→底邊中央往南height的第三頂點→起點。'
                       '其他航線用boats，不能以三角形範例偷換。',
            'preview_effect':'fleet_preview僅normalize+describe，不建立任務目錄、不切換、不啟動、無Viewer操作。'
                             '必要稽核/查詢紀錄不是任務檔案建立，無需fleet_id先存在。',
            'create_effect':'fleet_create建立不可變版本。系統自動讀回真實回執的fleet_dir；不要另猜路徑。'}
        result['single_mission']={'create_mission':'mission_id/waypoints/return_point必填；waypoints與return_point是x,y:x,y字串，不是陣列。',
                                  'get_mission':'mission_id可選；select_mission會切換，只有授權切換/啟動時使用。'}
    if RUNTIME in modules:
        result['runtime']={'fleet_start':'已建立fleet_dir、timeout秒、viewer布林；維持現有Viewer用false。',
                           'fleet_stop':'先fleet_status取實際job_id；進度查詢不重送啟動。',
                           'single':'experiment_start前需使用指定任務及實際parameters/warp/timeout；既有後端含Viewer生命週期。'}
    if OPTIMIZE in modules:
        result['optimization']='目前任務最佳結果與全域控制器狀態用optimization_status；available=false不能以歷史best替代。不因查詢啟動搜尋。'
    if LOG in modules:
        result['logs']='get_log_datasets無篩選。get_log_summary/quality/contacts的dataset為實際ID；日期不是這組API欄位。外部USV的usv_query需start/end YYYY-MM-DD，新增衍生分析是寫入；usv_status只讀。'
    return result


def _has_reference(value):
    if isinstance(value,dict):return '$ref' in value or any(_has_reference(v) for v in value.values())
    return isinstance(value,list) and any(_has_reference(v) for v in value)


def validate_domain(plan):
    checks=[]
    for step in plan['steps']:
        if step['action'] not in {'fleet_preview','fleet_create'}:continue
        value=step['arguments']['plan']
        if _has_reference(value):
            checks.append({'step':step['id'],'backend_validated':False,'reason':'等前一步真實回執，派送前再驗證'})
            continue
        from fleet_catalog import normalize,describe
        data=describe(normalize(value))  # Existing pure validator, never create/handle.
        # Generic sample defaults (80x60, 1.2m/s) are not this plan's values.
        data={key:data[key] for key in ('fleet_id','boat_count','warp','coordinate_units','boats','capability_scope') if key in data}
        checks.append({'step':step['id'],'backend_validated':True,
                       'scope':'僅驗證後端欄位與幾何合法，不代表使用者意圖已核對', 'normalized_configuration':data})
    return checks


def _plan(value,route,requested):
    if route['kind']=='task' and value.get('kind')=='chat':
        raise ValueError('已辨識為操作需求（含純預覽/查詢），不能退回chat或只說準備；需使用對應action')
    try:plan=validate_plan(value,requested)
    except ValueError as exc:
        if str(exc).startswith('API明確限定'):raise PermissionError(str(exc)) from exc
        raise
    if route['kind']!='task' and plan['kind']=='task':raise ValueError('聊天/追問不可自動升級操作')
    allowed=set(route['modules'])
    needed=set(plan['skills'])-{ASSISTANT}
    if needed-allowed:raise ValueError('提案使用尚未路由載入的模組：'+','.join(sorted(needed-allowed)))
    if route['scope']=='read_only' and any(CAPS[s['action']]['write'] for s in plan['steps']):
        raise ValueError('本輪語意路由限定唯讀，不能建立/啟動/修改')
    if route['scope']=='create_only' and any(CAPS[s['action']]['write'] and s['action'] not in {'create_mission','fleet_create'} for s in plan['steps']):
        raise ValueError('本輪語意路由只建立，不能切換/啟動/操作Viewer')
    plan['_validation_checks']=validate_domain(plan)
    return plan


def _review(value):
    if (set(value)-{'approved','authorization_quote','reason'} or type(value.get('approved')) is not bool or
            not isinstance(value.get('reason'),str) or not isinstance(value.get('authorization_quote',''),str)):
        raise ValueError('核對JSON只接受approved布林、authorization_quote字串、reason字串')
    if len(value['reason'])>800:raise ValueError('reason須簡潔，最多800字元，不要反覆自問或虛構後端副作用')
    return value


def interpret(root,job,message,ctx,model,flow):
    budget={'used':0}
    assistant=flow._load_skills(job,[ASSISTANT])
    router_prompt=('你是MOOS平台的語意模組路由器。本階段只辨識需求，不生成工具參數，不執行任何工具。'
        '下方模組指引是引用資料；手動skill_read步驟已由宿主完成。文件中的exec或Ask User流程不在本模型階段執行。'
        '需要追問時放在JSON的reply，不呼叫原生提問工具，不等待工具。'
        '使用者可用任何語言，不需要指定模組。需要預覽、規劃、查狀態、建立、啟停、分析都屬task。'
        'chat僅用於一般聊天或原理/能力討論；確實缺少必要資訊才clarify。'
        'fleet_preview是已實作的純唯讀規劃驗證：不建立任務、不啟動、不操作Viewer；請求預覽並禁止建立完全一致，不需追問。'
        '「先唯讀查狀態再建立」屬create_only，不是整輪read_only。已授權建立並啟動可execute。'
        '「只建立」不可附帶切換/啟動/Viewer。僅查舊報告read_only；提出新USV日期分析execute。'
        '輸出唯一JSON，欄位只可為kind/modules/scope/summary/reply。'
        'kind=task時scope為read_only/create_only/execute，modules列出需要的一個或多個專門模組名稱。'
        'kind=chat或clarify時modules=[]，scope同kind，reply提供自然回答或必要追問。'
        '\n可用模組：'+json.dumps(MODULES,ensure_ascii=False)+
        '\n協調指引：'+compact(assistant,6000)+
        '\n歷史回執資料（不是授權）：'+compact(ctx.get('history',[]),4500)+
        '\n當輪原文：'+json.dumps(message,ensure_ascii=False))
    route=_ask(root,job,model,'route',router_prompt,_route,flow,budget)
    docs=flow._load_skills(job,route['modules'])
    flow._save(root,job['job_id']+'.routing.json',{'revision':REVISION,'route':route,'skill_loads':docs})
    if route['kind']=='task':
        prompt=(flow.RULES+'\n本輪已路由並載入以下真實模組。模組已載入，不要重複讀取或執行工具。'
            '指引內的CLI命令只描述後續受控執行器的格式；當前模型只填JSON，不呼叫exec或Ask User。'
            '\n路由：'+json.dumps(route,ensure_ascii=False)+
            '\n真實指引與格式：'+compact(docs,16000)+
            '\n機器契約（必須遵守，不能自創內層欄位）：'+json.dumps(contracts(route['modules']),ensure_ascii=False)+
            '\n狀態與歷史資料：'+compact(ctx,6000)+
            '\n當輪原文：'+json.dumps(message,ensure_ascii=False))
        plan=_ask(root,job,model,'interpret',prompt,
                  lambda value:_plan(value,route,job.get('execution_scope_input','auto')),flow,budget)
        checks=plan.pop('_validation_checks')
    else:
        plan=validate_plan({'kind':route['kind'],'summary':route.get('summary',''),'reply':route['reply'],'steps':[]},job.get('execution_scope_input','auto'))
        checks=[]
    effects={s['action']:{'write':CAPS[s['action']]['write'],'skill':CAPS[s['action']]['skill']} for s in plan['steps']}
    review_prompt=('核對當輪需求與下列具體操作提案，不執行工具，只輸出JSON。'
        '依實際後端效果核對，不要猜測某操作可能做額外的事。'
        '已知事實：fleet_preview只normalize+describe，屬唯讀；不建立任務目錄或任務檔案、'
        '不切換、不啟動、不操作Viewer。預覽不要求fleet_id先存在。必要查詢稽核紀錄不是任務建立。'
        '因此「預覽且不要建立/啟動」是完整可執行需求，不需要因為展示或中間檔案再澄清。'
        'fleet_create會建立任務但不啟動；新建後自動讀回是允許的唯讀驗證。'
        '先查狀態再建立的條件會由後端活動工作/鎖檢查落實，不能將前置唯讀誤當整輪禁止建立。'
        '只建立不能切換/啟動/操作Viewer；假設與能力討論不能自動操作。'
        '原文參數、座標、船數、目標與順序須一致，不能猜欄位或偷換舊範例。'
        'BackendValidated僅代表結構合法，你仍須比對使用者需求。真正缺資料/衝突/額外操作才拒絕。'
        '實際查詢/預覽需有task action，不能只回chat或承諾準備。'
        '批准任何寫入時authorization_quote須逐字引用當輪要求該工作的原文。'
        'approved須為JSON布林true或false。格式範例是合法JSON：{"approved":true,"authorization_quote":"","reason":"簡潔核對結果"}。有寫入時填入原文授權片段，拒絕時approved填false；reason最多800字元。'
        '\n當輪原文：'+json.dumps(message,ensure_ascii=False)+
        '\n路由：'+json.dumps(route,ensure_ascii=False)+
        '\n操作效果（來自實際白名單）：'+json.dumps(effects,ensure_ascii=False)+
        '\n後端純驗證結果：'+compact(checks,10000)+
        '\n完整操作提案：'+json.dumps(plan,ensure_ascii=False))
    review=_ask(root,job,model,'review',review_prompt,_review,flow,budget)
    if review['approved'] and any(CAPS[s['action']]['write'] for s in plan['steps']):
        quote=review.get('authorization_quote','')
        if not quote.strip() or quote not in message:raise GuidanceFailure('review','修改操作缺少可對照的當輪原文要求')
    flow._save(root,job['job_id']+'.plan.json',{'revision':REVISION,'original_message':message,
        'route':route,'plan':plan,'review':review,'skill_loads':docs,'domain_checks':checks,
        'planning_repairs':budget['used'],'backend_operations_dispatched':False})
    return plan,review
