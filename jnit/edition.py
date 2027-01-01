"""A public, bounded edition. No raw prompts, message log, local paths or private threads."""
from datetime import date
from collections import Counter
import re
from urllib.parse import urlsplit
from .proof import P,J,I,L
from .council import industry_basis
from .discourse import neutral

def plain(value):
    msg=re.sub(r'(?:[（(【\[]\s*)?A\d+F(?:\d+Q?|cost)(?:[）)】\]])?|(?:[A-Za-z]:[\\/]|\\\\)\S+|[\w+.~-]+@[\w.-]+\.\w+|(?<!\d)1[3-9]\d{9}(?!\d)', '',str(value or ''))
    msg=re.sub(r'[。]{2,}', '。', re.sub(r'\s+',' ',msg)).strip(' ，。')
    return re.sub(r'(?<=系统)方向路线|(?<=应用)方向路线','',msg)

def url(s):
    try:
        a=urlsplit(s)
        if a.scheme in ('http','https') and a.hostname and not a.username and not re.search(r'token=|secret=|key=|signature=',s,re.I):return s
    except ValueError:pass
    return ''

def family(name):
    if re.search(r"\bRAG\b|检索增强|知识库问答",name,re.I) and not re.search("智能体|agent",name,re.I):return "rag"
    for key,pattern in FAMILIES.items():
        if re.search(pattern,name,re.I):return key
    return 'other'
FAMILIES=dict(agent=r'智能体|大模型|RAG|Agent|LLM|生成式AI',rec=r'推荐|召回|排序|搜广推|NDCG|BM25',analytics=r'数据分析|看板|经营分析|指标体系|报表')
TRANSFER=dict(agent='把检索、引用核对和错误处理串起来，面试时演示一次系统如何拒绝没有依据的请求',rec='保留同一组样本和基线，展示一次排序变化，解释指标变化和失败原因',analytics='从原始记录到一页分析结论，展示清洗过程、统计口径和一个异常值的追查',other='从一项真实岗位任务出发，交付可复现的结果并解释一次失败')
SMALL=dict(agent=('做一条可追溯的检索问答演示','保存输入、命中片段与答案，把缺少依据的样例改为追问或拒答','每条引用可回到片段，缺资料时没有虚构答案','多工具联动、框架对比和上线部署'),
 rec=('完成一份小样本召回对照','固定样本，比较基线与一次参数改动，保存排在前面的结果','两次评估的样本和分母一致，能解释一条错排','扩充语料、训练新模型和线上实验'),
 analytics=('交付一张图和一页分析说明','用同一份脱敏样本计算一个指标，比较分组结果并标出异常','图表能回算到原表，缺失值处理和统计口径明确','自动化看板和多源接入'),
 other=('做一份可复现的工作样例','跑通一条主流程，记录每一步的输入与结果','同一份输入能复现结果，能说明一次失败','并行的第二个项目和扩展功能'))


FAMILIES.update(rag=r'\bRAG\b|检索增强|知识库问答',engineering=r'数据工程|数据开发|数仓|ETL|数据管道',
                backend=r'后端|服务端|后台开发|服务开发',qa=r'软件测试|测试开发|接口测试|自动化测试')
FAMILIES['rec']=r'推荐算法|推荐系统|个性化推荐|推荐策略|搜广推|NDCG|召回率'
TRANSFER.update(rag='建立检索与生成两层评估，分别核验目标片段的命中情况和回答引文的准确性',
 engineering='对照原始记录复核处理结果，检验重复执行、迟到数据与批次回滚对结果的影响',
 backend='基于接口契约验证请求、持久化与错误恢复，并保留同一请求重复执行时的状态记录',
 qa='从业务规则提炼边界条件，使用固定输入复测异常路径，保存实际结果与预期结果的差异')
SMALL.update(rag=('检索问答核验样例','标注目标段落，分别记录召回与引用结果','能定位检索失败或回答偏差的发生环节','大规模评测和多工具联动'),
 engineering=('可复跑的批处理作业','加入重复和迟到记录后重新执行','复跑结果一致，错行可以追溯到批次','流式接入和集群部署'),
 backend=('单一业务接口的可复现实验','实现一次写入、重复请求与异常回退','记录响应和数据库状态并核验一致性','多服务拆分和压测'),
 qa=('核心接口回归测试集','记录正常、越界与重复请求的预期结果和实测结果','每个失败用例均附请求、响应与复现步骤','跨平台回归与全量性能测试'))

def review_points(data,rows):
    """A diagnosis is a proposed check. Attach only surviving, visible references."""
    usable={v["id"] for v in rows if not v["branch"]}
    points=[]
    for d in data.get("diagnosis",[]):
        if not d.get("name") or not d.get("diagnose"):continue
        item={k:plain(d.get(k)) for k in ("name","why","diagnose","fail")}
        item["refs"]=[x for x in d.get("refs",[]) if x in usable]
        if not item["refs"]:item["why"]=""
        if re.search("未写明|未说明|分工不明|未明确|尚不清楚|分工待",item["why"]):
            self_row=next((v for v in reversed(rows) if v["kind"]=="self" and not v["branch"]),None)
            if self_row:
                item["why"]="已收到本人分工说明，验证时逐项对照项目实现和复现结果"
                item["refs"].append(self_row["id"])
        points.append(item)
    return points

def reading_link(link):
    return bool(url(link)) and not re.search(r"/(?:api|commit|datasets?|resolve)/|download=true|/blob/.*\.(?:py|js|csv|zip|json|bin)(?:$|\?)",link,re.I)

def schedule(data,choice):
    b=data.get('budget') or {}
    route=next((v for v in data.get("routes",[]) if neutral(v['name'])==choice),{})
    week=int(b.get('weeks') or 0)
    cap=int(float(b.get('weekly') or 0)*60)
    if not route or not week or not cap:return {}
    work=[]
    tasks={v['id']:v for v in data.get('tasks',[])}
    reduced=bool(route.get('shortfall')) or len(data.get('schedule',[]))>week
    name,step,check,delay=SMALL[family(choice)]
    if reduced:
        reserve=max(0,min(90,int(b.get('reserve',20))))
        available=cap*week*(100-reserve)//100
        focus=min(available,19*60)
        if focus>=16*60:focus=focus//60*60
        if focus<8*60:
            name='完成一次样例走查'
            delay='完整演示、批量测试和部署'
            step='对照预期，记录一次样例的输入和输出'
            check='留下能复查的输入与一项观察'
        phases=[('复现一条样例，记下依赖、命令和输入。','另一人能按说明找到同样的输入'),
                ('准备正常、缺失和异常输入，事先写下期望。','每类都有预期结果，模拟数据单独标明'),(step,check),
                ('用原样本复测，提交简短说明和演示记录。','列出通过与失败数，并解释一次偏差')]
        if focus<8*60:phases=[(step,check)]
        elif data.get("project") and neutral(data.get("chosen",""))==choice:
            # Keep one verifiable slice of the selected project when the full route does not fit.
            name="在原项目中"+name
            checks = [plain(d["diagnose"]) for d in data.get("diagnosis",[]) if d.get("diagnose") and d.get("refs")]
            if checks:
                phases[0]=("准备项目复现环境并核对本人负责的环节",checks[0])
            phases[-1]=("将样例、基线、一次改动和复测结果整理为演示","能用相同输入复算结果，并解释一次偏差与个人负责的环节")
        for i in range(week):
            used=focus//week+(i<focus%week)
            idx=[j for j in range(len(phases)) if j*week//len(phases)==i] or [i*len(phases)//week]
            if used:work.append(dict(week=i+1,work=used,slack=cap-used,what='。'.join(plain(phases[j][0]) for j in idx),gate='。'.join(phases[j][1] for j in idx)))
    else:
        name=plain(data.get('project')) or name
        for v in data.get('schedule',[]):
            ids=[p['id'] for p in v['parts'] if p['id'] in tasks]
            work.append(dict(week=v['week'],work=v['work'],slack=cap-v['work'],what='、'.join(plain(tasks[k]['name']) for k in ids),
                             gate='。'.join(plain(tasks[k]['gate']) for k in ids if tasks[k]['minutes']==sum(p['minutes'] for z in data['schedule'] if z['week']<=v['week'] for p in z['parts'] if p['id']==k)) or '保存阶段产物，下周接续'))
    if work:
        present={v["week"] for v in work}
        for i in range(1,week+1):
            if i not in present:
                work.append(dict(week=i,work=0,slack=cap,what="机动时间，未安排新增任务",gate="按需复测或处理延期事项"))
        work.sort(key=lambda v:v["week"])
    total=sum(v['work'] for v in work)
    return dict(weeks=week,weekly=b['weekly'],hours=b['available'],full=route['hours'],fullBuffer=route.get('buffer_minutes'),estimated=not {'weeks','weekly'}<=set(b.get('confirmed',[])),
        project=plain(data.get("project")) if neutral(data.get("chosen",""))==choice else "",
        reduced=reduced,shortfall=route['shortfall'],name=name,weeksPlan=work,delay=delay if reduced else '',total=total,spare=cap*week-total,
        deferred=[plain(x) for x in route.get("deferred",[])],originalMinutes=route.get("original_minutes"),
        valid=bool(work and total<=cap*week and all(v['slack']>=0 and v['work']>=0 and v['week']<=week for v in work)))

def sources(rep,arts,nodes):
    branches={f["id"] for a in arts if a.get("branch") for f in a["findings"]}
    context={f['id']:a for a in arts for f in a.get('findings',[])}
    rows=[]
    for s in rep.get('sections',[]):
        k=s['role']
        if k==L:continue
        news={v['id']:v for v in s['sources']}
        for v in s['findings']:
            key=v['id'];n=nodes.get(key,{})
            if n.get("held") or n.get("superseded_by") or n.get("disposition") in ("撤回","否决","不采用"):
                continue
            if v.get("basis") in ("参考资料","参考材料","分工待核实"):
                continue
            conditional = (k == P and n.get("state") == "assumed"
                           and v["grade"] in ("约定","合理推断","自述") and v.get("refs"))
            if not conditional and (n.get("state") != "supported" or v["grade"] not in ("原文支持","自述")):
                continue
            page=next((news[r] for r in v['refs'] if r in news),{})
            href=url(page.get('url','')) if k!=P else ''
            if k!=P and (not href or not v.get('quote')):continue
            a=context.get(key,{})
            f=next((f for f in a.get('findings',[]) if f['id']==key),{})
            if k==I and not industry_basis(a,f):continue
            claim=plain(v['claim'])
            self_report=v['grade']=='自述'
            # A limitation in an approved summary belongs with the statement.
            # Never strip the second sentence or promote it to project evidence.
            shared = k==P and self_report and a.get("imported") and f.get("item_id")
            if shared:
                claim=plain(f.get("quote"))
            elif not claim or re.search('待核实|待复核|请补充|我会帮|待确认|暂时无法',claim):continue
            elif self_report:
                claim=re.split(r'。|；',claim.replace('本人说明','').strip())[0][:180]
                if not re.search('负责|分工|参与|贡献|完成|写的|做的|实现|写过',claim):continue
            if conditional and not self_report:
                claim = ("按资料约定，" if v["grade"] == "约定" else "合理推断，") + claim
            title=('本人说明' if self_report else '本机项目材料') if k==P else plain(page.get('title'))
            rows.append(dict(id=key,role=k,grade=v['grade'],refs=v['refs'],turn=n.get('turn'),text=claim,title=title,link=href,date=str(page.get('date') or '')[:10],
                      quote=plain(v.get('quote')) if href else '',kind='self' if self_report else 'project' if k==P else 'sample',branch=key in branches,topic=plain(v.get('topic'))))
            if shared:rows[-1]["profileItem"]=shared
    return rows

def select(rows,k,name=None,num=3,branch=False):
    group=family(name or '')
    pool=[v for v in rows if v['role']==k and v['branch']==branch and v['kind']!='self']
    if name:
        pattern=FAMILIES.get(group,re.escape(name))
        if group=="rag" and k==P:pattern+="|rerank|重排|分块|向量检索"
        if group=="agent" and k==P:pattern+="|rerank|重排|分块|chunk|工具调用|问答"
        if group=="agent" and k==I:pattern+="|客服|接待|对话|问答|大语言模型"
        pool=[v for v in pool if re.search(pattern,v['text']+' '+v['title']+' '+v.get('quote',''),re.I)]
    def priority(v):
        s=v['text']
        if k==P:return 4*bool(group=="agent" and re.search("重排|rerank|问答|工具调用|RAG",s,re.I))+2*bool(re.search('NDCG|召回率|准确率|指标',s,re.I))+int('.py' in s)
        if k==J:return 5*bool(group=="agent" and re.search("智能体|大模型应用|Agent",s,re.I))+2*bool(re.search('要求|掌握|熟悉|负责|开发|技能|需要',s))+int(not re.search('届|学历',s))
        return int(bool(re.search('已|上线|用于|应用|推出|发布',s)))
    pool.sort(key=lambda v:(priority(v),v.get("turn") or 0),reverse=True)
    chosen=[];seen=set()
    for v in pool:
        mark=v['link'] or v['text'][:26]
        if mark not in seen:seen.add(mark);chosen.append(v)
    return (chosen+[v for v in pool if v not in chosen])[:num]

def prepare_problem(result,old):
    rep=result["report"]
    arts=result["coordination"]["artifacts"]
    final=next((a for a in reversed(arts) if a.get("problem_driven") and a["intent"] in ("finalize_recommendation","revise_candidates","feedback_impact")),None)
    if not final:return
    rows=sources(rep,arts,result["coordination"]["evidence"]["nodes"])
    usable={v["id"]:v for v in rows}
    learning_art=next((a for a in reversed(arts) if a.get("learning",{}).get("routes")),None)
    learning=learning_art["learning"] if learning_art else None
    compare_only=bool(learning_art and learning_art.get("intent") in ("compare_paths","check_prerequisites")
                      and not any(a.get("intent") in ("draft_path","revise_path","finalize_plan","feedback_reschedule","feedback_redesign")
                                  for a in arts if a.get("learning",{}).get("routes")))
    data=next((s["data"] for s in rep.get("sections",[]) if s["role"]==L),{})
    choice=neutral(learning["routes"][learning["pick"]]["name"]) if learning else ""
    plan=schedule(data,choice) if (learning and not compare_only) else {}
    comparison=[]
    for rt in data.get("routes",[]):
        name=neutral(rt["name"])
        comparison.append(dict(name=name,hours=rt["hours"],gap=rt["shortfall"],goal=plain(rt.get("goal")),
                               risk=plain(rt.get("risk")),transfer=TRANSFER[family(name)],
                               examples=[v["id"] for k in (P,J,I) for v in select(rows,k,name,1)]))
    resources=[dict(title=plain(x.get("title")),url=url(x.get("url","")),use=plain(x.get("use")))
               for x in data.get("resources",[]) if reading_link(x.get("url",""))][:3]
    feedback=[]
    for event in result.get("feedback",[]):
        kind=event["kind"]
        if not event.get("actions"):continue
        affected=[v for v in arts if v.get("event")==event["id"]]
        ids=[f["id"] for a in affected for f in a.get("findings",[]) if f["id"] in usable]
        feedback.append(dict(kind=kind,source=event.get("source"),owner=event.get("target") or event.get("owner"),
                             effect="已纳入本轮结论" if event.get("adopted_by") else "已记录边界",refs=ids[:2],limit=""))
    checks=list(result["coordination"].get("completion_gaps",[]))
    previous=old.get("report",{}).get("edition",{})
    history=previous.get("history",[])+[dict(revision=rep.get("revision",1),change="按本轮问题更新有据结论",topic="question",roles=final.get("contributors",[]),outcome="问题交付")]
    rep["edition"]=dict(problemDriven=True,choice=choice,plan=plan,issued=date.today().isoformat(),
        checks=checks,sources=rows,changed=True,history=history,opinions=[],notes=[],extra=[],compare=comparison,
        resources=resources,diagnostics=review_points(data,rows) if data else [],focus=[r["id"] for r in rows],proofs=[],
        expert="",preferred=False,split=False,feedback=feedback,switch=plain(data.get("switch","")),
        conclusions=[dict(text=f["statement"],refs=f["evidence_refs"]) for f in final["findings"]
                     if f.get("state")!="superseded"],
        selfReport=next((r["id"] for r in reversed(rows) if r["kind"]=="self"),None))
    for section in rep.get("sections",[]):
        if section["role"] == P:
            section["coverage"] = next((a["coverage"] for a in reversed(arts) if a.get("coverage")), {})
            section["material_overview"] = list(dict.fromkeys(
                label for a in arts for label in a.get("material_overview", [])))
        section["publication"]=dict(date=date.today().isoformat(),checks=checks,choice=choice,
            rows=[r for r in rows if r["role"]==section["role"]],
            plan=plan if section["role"]==L else {},
            resources=resources if section["role"]==L else [])


def prepare(result,old,change,scoped):
    if result.get("coordination",{}).get("engine")=="coop-v10":
        return prepare_problem(result,old)
    rep=result['report']
    c=rep.get('council') or {}
    if not c or not rep.get('sections'):return
    previous=old.get('report',{}).get('edition',{})
    prior=previous if scoped else {}
    arts=result['coordination']['artifacts']
    nodes=result['coordination']['evidence']['nodes']
    rows=sources(rep,arts,nodes)
    data=next((s['data'] for s in rep['sections'] if s['role']==L),{})
    choice=neutral(c['chosen'])
    plan=schedule(data,choice)
    opinions=[dict(role=v['role'],choice=neutral(c['options'][v['pick']]),reason=plain(v['reason']),refs=v['refs'])
              for v in c.get('opinions',[]) if type(v.get('pick'))==int and v.get('refs') and v.get('mode')=='agent']
    usable={v['id']:v for v in rows}
    for op in opinions:
        if op['role']==P:
            reliable=[usable[r] for r in op['refs'] if r in usable]
            if len(reliable)!=len(op['refs']) or re.search("自述|负责|分工|个人贡献|参与",op['reason']):
                op['reason']="。".join(v['text'] for v in reliable[:1]) or "面试时可以用一条可复现的样例展示项目基础"
                op['refs']=[v['id'] for v in reliable[:1]]
    counts=Counter(v['choice'] for v in opinions)
    expert='、'.join(k for k in counts if counts[k]==max(counts.values()))
    comparison=[]
    for rt in data.get('routes',[]):
        name=neutral(rt['name'])
        comparison.append(dict(name=name,hours=rt['hours'],gap=rt['shortfall'],goal=plain(rt.get("goal")),risk=plain(rt.get("risk")),transfer=TRANSFER[family(name)],
                 examples=[v['id'] for k in (P,J,I) for v in select(rows,k,name,1)]))
    topic=(change or {}).get('kind','')
    new_events=[v for v in result.get('feedback',[]) if v.get("id") not in {e["id"] for e in old.get("feedback",[])}]
    current_event=new_events[-1] if new_events else (change or {})
    past=list(previous.get('history',[]))
    records=[a for a in arts if a.get("forum",{}).get("refs") and not a["forum"].get("fallback") and all(nodes.get(r,{}).get("state") not in ("superseded","withdrawn","rejected") and not nodes.get(r,{}).get("held") for r in a["forum"]["refs"])]
    notes=[]
    for key,label in [('discussion','取舍'),('horizon','长期发展'),('explore','备选方向')]:
        match=[a for a in records if a['forum']['topic']==key]
        if not match:continue
        a=match[-1]
        if key=="discussion":
            for item in match:
                if item["forum"].get("key")==a["forum"].get("key"):
                    refs=[r for r in item["forum"]["refs"] if r in usable]
                    if refs:notes.append(dict(topic=key,label=label,role=item['role'],text=plain(item['speaker_text']),refs=refs))
            continue
        line=plain(a['speaker_text'])
        if key=='explore' and plan:
            from .discourse import trial_copy
            samples=select(rows,J,None,1,True)
            if not samples:continue
            line=trial_copy(choice,plan['hours'],samples[0]['text'])
            notes.append(dict(topic=key,label=label,role='学习规划',text=plain(line),refs=[samples[0]['id']]))
            continue
        if key=='horizon' and plan:
            line=TRANSFER[family(choice)]+"。这项能力可以迁移到类似岗位。短期的工时缺口不会直接改变长期判断"
            if family(choice)=='agent' and any(re.search("重排|rerank",v["text"],re.I) for v in rows if v['role']==P):
                line="把已有的重排测试扩展到业务场景，例如同一组输入打开和关闭策略后分别检查排序。验证与解释结果的能力能迁移到推荐和智能体应用，当前工时只影响先做哪一部分"
            refs=[v["id"] for v in select(rows,P,choice,1)+select(rows,I,choice,1)]
            notes.append(dict(topic=key,label=label,role='综合判断',text=line,refs=refs))
            continue
        line=re.sub(r"^(?:我?同意.{1,24}?[，。]|前一位说.{1,24}?[，。])(?=.{36})","",line)
        line=re.sub(r"^(?:不过|但是|但)","",line)
        notes.append(dict(topic=key,label=label,role=a['role'],text=line,refs=a['forum']['refs']))
    if "horizon" in current_event.get("intents",[]) and topic=="explore":
        notes=[n for n in notes if n["topic"]!="horizon"]
        notes.append(dict(topic="horizon",label="长期发展",role="综合判断",
                          text=TRANSFER[family(choice)]+"。长期发展应以这些能力在不同业务中的复用情况进行评估，现阶段工时仅用于确定本期交付范围",
                          refs=[v["id"] for v in select(rows,P,choice,1)+select(rows,J,None,1,True)]))
    elif scoped and not any(v["topic"]=="horizon" for v in notes) and prior.get('choice')==choice:
        notes.extend(v for v in prior.get('notes',[]) if v["topic"]=="horizon" and all(r in usable for r in v["refs"]))
    extra=select(rows,J,None,2,True)+select(rows,I,None,1,True)
    extra_ids=[v['id'] for v in extra]
    checks=[]
    if not rep.get('decision_state',{}).get('published'):checks.append('合议还有影响结论的证据要核实')
    if not plan.get('valid') or neutral(data.get('chosen',''))!=choice:checks.append('排期和当前方向需要重新对齐')
    for k in [P,J,I]:
        if k==P and any(r.get("profileItem") and not r["branch"] for r in rows):continue
        if not select(rows,k):checks.append(k+'缺少能直接引用的材料')
    if topic=='explore' and not any(v['role']==J and v['branch'] and nodes.get(v['id'],{}).get('turn') in {t['turn'] for t in result['turns']} for v in rows):checks.append('新方向还没有取得具体岗位原文')
    changed=not prior or prior.get("preferred")!=(c.get("preferred") is not None) or prior.get('choice')!=choice or plan!=prior.get('plan') or notes!=prior.get('notes') or prior.get('extra')!=extra_ids or rows!=prior.get('sources') or opinions!=prior.get('opinions')
    if scoped and prior:
        rep['revision']=old['revision']+int(changed and not checks)
        result['revision']=rep['revision']
    if checks and prior:rep['lastGood']=prior.get('lastGood') or old.get('id')
    if changed and not checks:
        desc='首版建议，先准备'+choice
        if prior:
            if choice!=prior['choice']:desc='从'+prior['choice']+'转为'+choice+('，按你的投递意向安排' if c.get('preferred') is not None else '，根据新证据调整')
            elif topic=="preference":desc="确认投递意向，继续准备"+choice
            elif prior.get('plan',{}).get('hours')!=plan.get('hours'):desc=f"准备时间从{prior.get('plan',{}).get('hours',0):g}小时改为{plan['hours']:g}小时"+('，缩小作品范围' if plan['reduced'] else '，重新排期')
            elif prior.get("plan",{}).get("full")!=plan.get("full"):
                desc=f"完整方案从{prior.get('plan',{}).get('full')}小时调整到{plan.get('full')}小时，详见本版实践安排"
            else:desc={'discussion':'补充顾问对取舍的讨论','explore':'补充备选岗位和试做建议','horizon':'补充长期发展判断','lookup':'补充'+str(current_event.get('owner',''))+'依据'}.get(topic,'更新相关依据和建议')
        elif previous:desc="按本轮材料和要求重新评估，当前建议先准备"+choice
        past.append(dict(revision=rep.get('revision',1),change=desc,topic=topic or 'first',roles=list(dict.fromkeys(t['role'] for t in result.get('turns',[]))),outcome='调整主线' if prior and prior['choice']!=choice else '补充依据' if prior else '初次交付'))
    resources=[dict(title=plain(x.get('title')),url=url(x.get('url','')),use=plain(x.get('use'))) for x in data.get('resources',[]) if reading_link(x.get('url',''))][:3]
    if family(choice) in FAMILIES:
        patterns=FAMILIES[family(choice)]+("|LangGraph|工具调用|对话|转人工" if family(choice)=="agent" else "")
        if family(choice)=="analytics":patterns+="|SQL|Excel|Power BI|pandas"
        if family(choice)=="qa":patterns+="|pytest|回归|用例|断言"
        if family(choice)=="backend":patterns+="|接口|幂等|FastAPI|事务"
        resources=[v for v in resources if re.search(patterns,v['use']+' '+v["title"],re.I)]
    for v in resources:
        if 'GitHub - ' in v['title']:v['title']=v['title'].split('GitHub - ')[1].split(':')[0].strip()
    feedback=[]
    for event in result.get("feedback",[]):
        kind=event["kind"]
        if kind not in ("eligibility","preference","time","ownership","lookup","direction","explore","discussion","repository","exclude","remove_direction","restore"):continue
        if not event.get("actions"):continue
        affected=[v for v in arts if v.get("event")==event["id"]]
        ids=[f["id"] for a in affected for f in a.get("findings",[]) if f["id"] in usable]
        limits=[plain(s) for a in affected for s in a.get("unresolved",[]) if isinstance(s,str) and a["role"] in (J,I)]
        used=bool(event.get("adopted_by"))
        effect="用于本次决策" if used else "独立比较，维持原计划" if kind=="explore" else "补充讨论意见" if kind=="discussion" else "补充资料，未列入排序依据" if ids else "未列入本次排序依据"
        if kind=="time" and used and plan:effect=f"按 {plan['weeks']} 周、每周 {plan['weekly']:g} 小时排期"
        if kind=="preference" and c.get("preference_id")==event["id"]:effect="按投递意向优先安排"+choice
        if kind=="ownership" and any(usable[k]["kind"]=="self" for k in ids):
            effect="按本人陈述记录分工"+("，用于本次决策" if used else "，另行核验实现")
        feedback.append(dict(kind=kind,source=event.get("source"),owner=event.get("target") or event.get("owner"),effect=effect,
                              refs=ids[:2],limit=limits[0] if limits and kind in ("lookup","eligibility") else ""))
    edition=rep['edition']=dict(feedback=feedback,choice=choice,expert=expert,preferred=c.get('preferred') is not None,split=len(counts)>1,checks=checks,
        changed=changed and not checks,history=past,issued=date.today().isoformat() if changed else prior.get('issued'),sources=rows,compare=comparison,notes=notes,
        extra=extra_ids,plan=plan,opinions=opinions,resources=resources,
        diagnostics=review_points(data,rows),switch=plain(data.get("switch")),
        coverage={k:len({v["link"] for v in rows if not v["branch"] and v["role"]==k and v["link"]}) for k in (J,I)},
        focus=[v['id'] for k in (P,J,I) for v in (select(rows,k,choice,2) or (select(rows,k,None,1) if k==P else []))],
        selfReport=next((v['id'] for v in reversed(rows) if v['kind']=='self'),None),
        proofs=[v['id'] for v in reversed(rows) if v['role']==P and '.py' in v['text']][:2])
    for s in rep['sections']:
        s['publication']={'date':edition['issued'],'checks':checks,'choice':choice,'rows':[v for v in rows if v['role']==s['role']]}
        if s['role']==L:s['publication'].update(plan=plan,resources=resources)
