"""Four independent, attributed judgements and a deterministic, inspectable choice."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import re
from .advisors import instructions
from .discourse import neutral
from .agents import Reply
from .proof import P,J,I,L,digest,gaps,role_gaps
from .publication import FINAL, is_final_artifact
from .deliverables import clean
from .revisions import topics
from .capabilities import upgrade
from .context_budget import workflow_ask
from .cancellation import bind_stop_event, check_stop, _worker
from .report_versions import cut_line

ROLES=(P,J,I,L)
REMITS={
 P:"比较作品基础、亲手做的工作与可迁移经验。只把有本人说明的分工称为自述。不要把项目效果记给个人。",
 J:"对照招聘原文提出最先要补的具体岗位差距，区分备选工具和硬门槛，勿由样本推断可投资格。",
 I:"从已落地的具体业务中提取一个值得练习的场景。说明案例为何支持该路径，不预测岗位数量。",
 L:"比较各路线在本次预算内能完成的作品和验收项目。若全都超时仍可推荐最值得先完成的部分。"}
SKIP=FINAL|{"feedback_confirm","feedback_boundary","feedback_respond"}


def industry_basis(a,f):
    if f.get("evidence_type")=="community_opinion":return False
    # Prefer actual implementations. Job ads are signals of tasks only.
    sources=[s for s in a.get("sources",[]) if s.get("id") in f.get("evidence_refs",())]
    return any(not re.search(r"jobs?[./]|career[s]?[./]|recruit|zhaopin|liepin|实习生|岗位职责|任职要求|招聘",str(s.get("url",""))+str(s.get("title","")),re.I) for s in sources)


def active_rows(history):
    state=history["协作状态"]
    good=set(state.get("decision_refs",()))
    arts=state["artifacts"]
    plan=next((a for a in reversed(arts) if a.get("learning",{}).get("routes")),None)
    previous=next((a for a in reversed(arts) if is_final_artifact(a)),{})
    out={k:[] for k in ROLES}
    hiring=[]
    # Latest direction supersedes research done for the old objective.
    cutoff=max((i for i,a in enumerate(arts) if a.get("new_direction") and a["role"]==J),default=0)
    for i in range(len(arts)-1,-1,-1):
        a=arts[i]
        k=a["role"]
        if a.get("branch") or a["intent"] in SKIP or (k in (J,I) and i<cutoff) or (k==L and a!=plan):continue
        for f in a["findings"]:
            if f["id"] not in good or f.get("boundary") or f.get("state")=="superseded":continue
            if k==L and f.get("product")!="L03":continue
            if k==P and f.get("state")!="supported" and re.search("负责人|分工|本人|亲自|担任|负责",f.get("statement","")):continue
            q=clean(f.get("quote"))
            if k in (J,I) and (not q or f.get("state")!="supported"):continue
            if k in (J,I):
                title=next((s.get("title","") for s in a.get("sources",[]) if s["id"] in f["evidence_refs"]),"")
                text=clean(title)[:45]+"「"+q[:150]+"」"
            elif k==P:
                text=(f.get("provenance") or "项目材料")+" · "+f["statement"][:146]
            else:text=f["statement"][:155]
            if k==I and f.get("evidence_type")=="community_opinion":
                out[k].append([f["id"],"个人观点摘要，不代表行业总体。"+text])
                continue
            if k==I and not industry_basis(a,f):
                hiring.append([f["id"],"招聘侧线索，限于工作场景 · "+text])
                continue
            out[k].append([f["id"],text])
    if not out[I]:out[I]=hiring
    return plan,previous,{k:v[:12] for k,v in out.items()}


def routes(plan):
    p=plan["learning"]
    options=[]
    for i,r in enumerate(p["routes"]):
        cost=r["cost"]
        cap=cut_line(dict(budget=p["budget"],tasks=p["shared"]+r["tasks"],schedule=cost["schedule"])) or {}
        options.append(dict(index=i,name=r["name"],hours=cost["hours"],shortfall=cost["shortfall"],
                        available=p["budget"]["available"],project=r["project"][:145],
                        **{k:[t["name"] for t in cap.get(k,[])] for k in ("finish","progress","defer")}))
    return options


def preference(arts,state,options):
    hint=next((e for e in reversed(state.get("constraints",[])) if e.get("kind")=="preference"),None)
    if not hint:return None
    latest=next((i for i,a in enumerate(arts) if a.get("new_direction")),-1)
    if latest>=0 and not any(a.get("event")==hint["id"] for a in arts[latest:]):return None
    head=re.split(r"[，,。；]|备选|作为备选",hint["text"])[0]
    positive=re.split("作为备选|备选|其次",hint["text"])[0]
    positive=re.sub(r"[，,。；][^，,。；]+$","",positive) if "备选" in hint["text"] else positive
    def tags(s):
        return {i for i,p in enumerate(("智能体|agent","rag|检索增强|知识库","推荐算法|推荐系统","数据分析|商业分析","数据工程|数仓","后端")) if re.search(p,s,re.I)}
    exact=[r["index"] for r in options if tags(r["name"])&tags(positive)]
    if len(exact)==1:return exact[0]
    wanted=set(topics(hint.get("topic") or head))
    candidates=[r["index"] for r in options if set(topics(r["name"]))&wanted or r["name"] in head]
    return candidates[0] if len(candidates)==1 else None


def aggregate(options,opinions,preferred):
    count=[sum(o["pick"]==i for o in opinions) for i in range(len(options))]
    fit=[r["index"] for r in options if not r["shortfall"]]
    if preferred is not None and preferred in range(len(options)):
        return preferred,"采纳你明确的投递偏好"+("，完整路线超出预算，先交付能完成的部分" if options[preferred]["shortfall"] else "，完整路线在预算内"),count
    pool=fit or list(range(len(options)))
    score=max(count[i] for i in pool)
    best=[i for i in pool if count[i]==score]
    # Fewer missing hours then existing work break ties. An explicit abstention is not a vote.
    winner=min(best,key=lambda i:(options[i]["shortfall"],opinions[0]["pick"]!=i,i))
    why=("先选当前能交付的路线" if fit and len(fit)<len(options) else "综合各方独立建议")
    if len(best)>1:
        why+="，意见接近时依次看工时缺口、已有作品和原计划顺序"
    else:
        why+=f"，其中{score}位建议从这里开始"
    return winner,why,count


def endorsed(role,line,selected):
    raw=" ".join(text for _,text in selected)
    if not line or not selected or upgrade(line) or re.search(r"已掌握|已具备|你做过|你已经|你已有|你在.{0,25}(?:实现|搭建|完成|参与|主导)|经历可直接|你有.{0,12}经验|保证通过",line):return False
    if role==J and (gaps(line,raw) or role_gaps(line,raw)):return False
    if any(n not in raw for n in re.findall(r"\d+(?:\.\d+)?%?",line)):return False
    if re.search("唯一|必然|保证录用|稳过|肯定录用|招聘增长|岗位更多|你独立|你已掌握|全量上线",line):return False
    return True


def opinion(model,role,rows,options,old,stop,voices=None):
    bind_stop_event(stop)
    check_stop()
    own=rows[role]
    paired={P:J,J:P,I:J,L:P}[role]
    safe=[dict(o,name=neutral(o["name"])) for o in options]
    if role==L:
        own=[[key,neutral(v.replace("（主选）","").replace("（备选）",""))] for key,v in own]
    data=dict(路线=safe if role==L else [o["name"] for o in safe],
              本方依据=own,参考顾问=paired,参考意见素材=rows[paired][:3])
    if voices:data["讨论中其他顾问的取舍，仅作参考"]=voices
    sig=digest(data)
    prior=next((x for x in old if x["role"]==role and x.get("key")==sig and x.get("mode")=="agent"),None)
    cached=getattr(_worker,"council_cache",{})
    if sig in cached and cached[sig].get("role")==role:
        return dict(cached[sig],reused=True)
    if prior:return dict(prior,reused=True)
    prompt=instructions(role)+REMITS[role]+"""
优先说明场景和做法。个人分工必须标明自述。用“项目中有”描述团队产物，避免“你已有”。招聘侧线索只能说明工作内容。你正在与其他顾问共同选择优先准备的路线。结合一个具体事实给出本方专业意见，保留分歧。偏好由程序另行处理。参考材料只供理解，不要引用其他顾问的编号。只选确有依据的方向，证据不足可弃权。仅返回 JSON
{"pick":0,"reason":"用一句自然中文说明依据和该方向最值得先做的事，70字以内，不写编号或排期数字","refs":["本方依据的编号"],"switch":"改变本方意见的一项条件"}。pick 从0开始，弃权填null。"""
    valid={x[0]:x[1] for x in own}
    if not own:
        return dict(role=role,pick=None,reason="本轮缺少可核实的本方判断，暂缓表态。",refs=[],mode="missing",key=sig)
    value=workflow_ask(model,"council."+role,prompt,data,dict(data,本方依据=own[:5]))
    choice=value.get("pick")
    if type(choice)!=int or choice not in range(len(options)):choice=None
    refs=list(dict.fromkeys(x for x in value.get("refs") or [] if isinstance(x,str) and x in valid))[:3]
    line=clean(value.get("reason"))[:140]
    line=re.sub(r"(?:[（(【\[]\s*)?A\d+F(?:\d+Q?|cost)(?:\s*[）)】\]])?","",line)
    if role==L and refs and type(choice)==int and len(own)==len(options):
        chosen=options[choice]
        refs=[own[choice][0]]
        action=(chosen["finish"] or chosen["progress"] or chosen["defer"])
        if action:
            line="我会先排"+action[0]+"。"+("这条路线还需要缩减，先验收能做完的部分。" if chosen["shortfall"] else "预计可以按期做完并留出缓冲。")
            return dict(role=role,pick=choice,reason=line,refs=refs,mode="agent",key=sig)
    if role in (J,I) and re.search(r"普遍|绝大多数|都只要求|一律要求|行业必然|全面取代",line):
        line=""
    if role==I and own[0][1].startswith("招聘侧线索"):
        line=""
    if not endorsed(role,line,[(r,valid[r]) for r in refs]) and refs and choice is not None:
        # Keep the agent's explicit selection; replace unsupported narrative only with the cited excerpt.
        excerpt=valid[refs[0]]
        line="判断依据是"+excerpt
        return dict(role=role,pick=choice,reason=line,refs=refs,mode="agent",key=sig,narrowed=True)
    if not endorsed(role,line,[(r,valid[r]) for r in refs]):
        # Preserve a verifiable fact without attributing a synthetic vote to the role.
        line="我能确认的依据是"+valid[refs[0] if refs else own[0][0]][:145]
        return dict(role=role,pick=None,reason=line,refs=refs or [own[0][0]],mode="evidence",key=sig)
    return dict(role=role,pick=choice,reason=line,refs=refs,mode="agent",key=sig,
                switch=clean(value.get("switch"))[:105])


def cached_opinion(model,role,rows,options,old,stop,voices,cache):
    # Thread-local input avoids passing another role's successful opinion as evidence.
    _worker.council_cache=cache
    try:
        return opinion(model,role,rows,options,old,stop,voices)
    finally:
        _worker.council_cache={}


def synthesize(model,history):
    """Answer the actual goal from valid findings, without requiring four roles or a plan."""
    state=history["协作状态"]
    good=set(state.get("decision_refs",[]))
    facts={}
    owners={}
    for a in state["artifacts"]:
        if is_final_artifact(a) or a.get("branch"):continue
        for f in a.get("findings",[]):
            if f["id"] in good and not f.get("boundary"):
                facts[f["id"]]=dict(role=a["role"],text=f["statement"],state=f.get("state"))
                owners[f["id"]]=a["role"]
    from .learning import joint_cost
    combined=next((joint_cost(a["learning"]) for a in reversed(state["artifacts"])
                   if a.get("learning",{}).get("routes") and not a.get("branch")
                   and any(f.get("id") in facts and f.get("product")=="L03" for f in a["findings"])),{})
    reviews=[]
    for a in state["artifacts"]:
        review=a.get("outlook")
        if not review or a.get("branch"):continue
        ids = {ref:f["id"] for f in a.get("findings",[]) if f["id"] in facts
               for ref in f.get("evidence_refs",[])}
        refs = review["refs"]+review["opinions"]
        if refs and all(r in ids for r in refs):
            reviews.append(dict(建议=review["advice"],限制=review["reason"],
                                改判信号=review["signal"],依据=[ids[r] for r in refs]))
    data=dict(goal=history["用户目标"],conditions=history.get("补充条件",[]),facts=facts,
              行业判断及反证=reviews[-2:],路线合并预算=combined)
    prompt="""根据已有有效判断回答用户的原问题。只整合输入中的证据，不新增外部事实。
不要求每个角色发言，不要求必须有学习方案。用户只问局部问题时交付该问题的结论。
各条路线分别能放进预算不代表可以并行，合并工时以程序复算为准。采用最后有效版本，已作废或被新排期取代的工时不能叠加。有学习方案时沿用已有预算和阶段，不编造工时；没有方案时不能声称已经排好学习计划。
保留未解决的分歧和条件，不把项目成果升级为个人独立能力。引用行业判断时区分正式证据与作者观点，保留反例和改判条件。
让用户先看到推荐及原因，再给下一步行动。只在 evidence_refs 写内部编号。
返回 JSON {"findings":[{"statement":"一项回答或有边界的建议，最多100字","evidence_refs":["输入中支持该项的真实判断编号"],"dimension":"conclusion/action/condition"}],"limitations":["影响使用的具体边界"]}。
最多六项，每项只包含所引依据支持的内容。只引用输入已有编号，不把条件、偏好当作事实证明。"""
    from .negotiation import comparison,COMPARISON_POLICY
    current=comparison(state["artifacts"],facts)
    changes=[a["impact"] for a in state["artifacts"] if not a.get("branch") and a.get("impact")
             and all(a["impact"].get(k) in facts for k in ("prior","incoming"))
             and any(f.get("id") in facts for f in a.get("findings",[]))]
    data.update(当前准备方案=current,已核对的取舍=changes[-3:])
    prompt+=COMPARISON_POLICY+"本期执行主线按最新有效排期，暂选不等于终身职业结论。"
    value=workflow_ask(model,"discussion.summary",prompt,data,data)
    findings=[]
    for row in value.get("findings",[])[:6] if isinstance(value,dict) and isinstance(value.get("findings"),list) else []:
        if not isinstance(row,dict) or not isinstance(row.get("statement"),str):continue
        refs=row.get("evidence_refs")
        if not isinstance(refs,list) or not refs or any(not isinstance(r,str) or r not in facts for r in refs):continue
        findings.append(dict(statement=row["statement"][:400],evidence_refs=list(dict.fromkeys(refs)),
                             dimension=row.get("dimension","conclusion"),state="assumed"))
    limitations=value.get("limitations",[]) if isinstance(value,dict) else []
    limitations=[str(v)[:250] for v in limitations[:4]] if isinstance(limitations,list) else []
    text="\n".join(f["statement"] for f in findings) or "已有材料不足以形成有据结论，保留已完成的核查结果。"
    return Reply(answer=text,artifact=dict(status="done" if findings else "partial",brief=text[:220],
        message=text,problem_driven=True,findings=findings,comparison=current,caveats=limitations,
        contributors=list(dict.fromkeys(owners[r] for f in findings for r in f["evidence_refs"])),
        delivery_type="conditional" if limitations else "answer"))


def decide(model,history,dispatch):
    if dispatch.get("problem_driven"):
        return synthesize(model,history)
    state=history["协作状态"]
    plan,previous,rows=active_rows(history)
    if not plan:raise ValueError("还缺学习方案，请先安排实践路线")
    options=routes(plan)
    prev=previous.get("council",{}).get("opinions",[])
    stop=getattr(_worker,"stop",None)
    cache=dispatch.setdefault("council_cache",{})
    failures=[]
    opinions=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        # Keep context stable on preference-only changes. Never carry a superseded fact.
        voices=[(a["role"],a["speaker_text"][:106]) for a in state['artifacts']
                if a.get("forum",{}).get("topic") in ("compare","discussion") and a["forum"].get("fresh")
                and all(r in state["decision_refs"] for r in a["forum"]["refs"])][-3:]
        work=[pool.submit(cached_opinion,model,k,rows,options,prev,stop,
                          [v for v in voices if v[0]!=k],cache) for k in ROLES]
        for role,future in zip(ROLES,work):
            try:
                result=future.result()
                cache[result["key"]]=deepcopy(result)
                opinions.append(result)
            except (RuntimeError,ValueError,TypeError,KeyError,IndexError,OSError) as error:
                check_stop()
                failures.append((role,error))
    check_stop()
    if failures:
        from .model import ServiceUnavailable
        error=next((e for _,e in failures if isinstance(e,ServiceUnavailable)),failures[0][1])
        error.failed_roles=[r for r,_ in failures]
        error.executor="四方合议"
        raise error
    # Preserve a real, evidence-backed position taken in the current discussion.
    start=max((i for i,a in enumerate(state["artifacts"]) if is_final_artifact(a) or a is plan),default=-1)
    for a in state["artifacts"][start+1:]:
        f=a.get("forum") or {}
        role=a["role"]
        if not f.get("fresh") or f.get("topic") not in ("compare","discussion") or type(f.get("pick"))!=int:continue
        matched=[ref for ref in f["refs"] if ref in dict(rows[role])]
        if not matched or not any(x["id"] in state["decision_refs"] for x in a["findings"]):continue
        idx=ROLES.index(role)
        if f["pick"]==opinions[idx]["pick"]:opinions[idx]["discussion"]=a["id"]
    preferred=preference(state["artifacts"],state,options)
    pick,why,count=aggregate(options,opinions,preferred)
    main=options[pick]
    names=[r["name"] for r in options]
    costs=[f["id"] for f in plan["findings"] if f.get("product")=="L03" and f["id"] in state["decision_refs"]]
    refs=list(dict.fromkeys([r for o in opinions for r in o["refs"]]+costs))
    hint=None
    if preferred is not None:
        hint=next((v["id"] for v in reversed(state.get("constraints",[])) if v.get("kind")=="preference"),None)
        # The evidence graph records preferences separately in conditions, never as a factual citation.
    if len(costs)==len(options):
        why+=f"。本次可用{main['available']:g}小时，"+ "、".join(f"{v['name']}需{v['hours']:g}小时" for v in options)
    supporting=[o for o in opinions if o["pick"]==pick]
    different=[i for i,n in enumerate(count) if i!=pick and n]
    if different:
        alt=max(different,key=lambda i:count[i])
        number=count[alt]
        who="四位顾问都" if number==4 else f"另有{number}位顾问" if supporting else f"有{number}位顾问"
        why+=f"。{who}建议先做{names[alt]}"+("，这次按你的偏好先做一个小验证，保留这条备选" if preferred is not None else "，保留为备选")
    line=f"先准备{main['name']}。{why}。"
    if supporting:
        best=next((o for o in supporting if not o.get("narrowed")),supporting[0])
        line+=best["reason"]
    def row(s,r,d):
        return dict(statement=s,evidence_refs=r,dimension=d,state="assumed" if r else "tentative")
    findings=[row(line,refs,"choice")]
    for o,dim in zip(opinions,("foundation","gap","industry","feasibility")):
        if not o["refs"]:continue
        pick_name=names[o["pick"]] if o["pick"] is not None else "保留意见"
        findings.append(row(f"{o['role']} · {pick_name}，{o['reason']}",o["refs"],dim))
    costrefs=costs
    action=("先完成"+"、".join(main["finish"])+"。" if main["finish"] else "")
    if main["progress"]:action+="这次只能做完一部分的是"+"、".join(main["progress"])+"。"
    if main["defer"]:action+="下阶段再安排"+"、".join(main["defer"])+"。"
    if action and costrefs:findings.append(row(action,costrefs,"action"))
    for other in options:
        i=other["index"]
        if i==pick:continue
        if costrefs:
            findings.append(row(f"备选为{other['name']}。想优先做这类岗位时，可尝试{other['project'][:95].rstrip('。')}。",costrefs,"alternative"))
    changes=[]
    if previous:
        old=previous.get("council",{}).get("chosen")
        if old:changes.append(("继续准备"+old if old==main["name"] else "从"+old+"改为"+main["name"])+"。"+why+"。")
    council=dict(opinions=opinions,chosen=main["name"],selection=why,preferred=preferred,preference_id=hint,
                 votes=count,options=names,contributors=[o["role"] for o in opinions if o["refs"]])
    next_step=("下一步先做"+main["finish"][0]+"。" if main["finish"] else action)
    gap=main["shortfall"]
    work=("先做"+main["finish"][0]+"。" if main["finish"] else "先缩小任务范围，完成一项可验收的演示。")
    prefix=("按你的投递选择，" if preferred is not None else "")
    message=prefix+"建议先准备"+neutral(main["name"])+"。"+(f"完整方案还差{gap:g}小时，" if gap else f"预计用{main['hours']:g}小时，")+work
    if different:message+=f"{count[alt]}位顾问更倾向{neutral(names[alt])}，这条路线也值得保留。"
    if previous.get("council",{}).get("chosen")==main["name"] and not preferred:
        message="更新后的安排是先准备"+neutral(main["name"])+"。"+work+("完整方案仍超出预算，延期任务列在报告里。" if gap else "按目前的时间可以排下。")
    return Reply(answer=message,artifact=dict(status="done",message=message,brief=message,
              route_pick=pick,changes=changes,findings=findings,delivery_type="conditional",council=council))


def plan_line(path,compare=False):
    r=path["routes"][path["pick"]]
    b=path["budget"]
    tag="按" if {"weekly","weeks"}<=set(b.get("confirmed",[])) else "暂按"
    c=r["cost"]
    outcome=f"还差{c['shortfall']:g}小时，优先保留核心任务。" if c["shortfall"] else "能排进这段时间。"
    if compare and len(path["routes"])>1:
        estimates="，".join(f"{o['name']}约{o['cost']['hours']:g}小时" for o in path["routes"])
        return f"{tag}{b['weeks']}周、每周{b['weekly']:g}小时算，共{b['available']:g}小时。含缓冲，{estimates}。"+("两条都要缩小范围，先保留能验收的任务。" if all(o["cost"]["shortfall"] for o in path["routes"]) else "我会按最终选定的方向排出每周任务。")
    name=neutral(r["name"])
    return f"{name}路线，{tag}{b['weeks']}周、每周{b['weekly']:g}小时，共{b['available']:g}小时。含缓冲需要{c['hours']:g}小时，"+outcome


def visible_voice(c,a):
    """Public factual speech is composed from live individual rows, not unverified narrative."""
    from .capabilities import live
    role=a["role"]
    if a.get("council") or a.get("reconciled") or a.get("audited"):return clean(a.get("message") or a.get("brief"))
    valid=[f for f in a["findings"] if f.get("id") and live(c.graph,f["id"])]
    if a.get("learning",{}).get("routes"):
        note=a["learning"].get("revision_note")
        if note and any(f.get("statement")==note for f in valid):return clean(note)
        if a.get("intent") in ("compare_paths","check_prerequisites") and a["learning"].get("summary"):
            return clean(a["learning"]["summary"])
        plan=a["learning"]
        line=plan_line(plan,a.get("intent") in ("draft_path","feedback_redesign"))
        tasks=plan.get("shared",[])+plan["routes"][plan["pick"]].get("tasks",[])
        if tasks:
            first=tasks[0]
            line+=" 建议先做"+first["name"]+"，交付"+first["output"].rstrip("。")+"。"
        return line
    if a["intent"].startswith("feedback_") and a["intent"] in ("feedback_boundary","feedback_confirm","feedback_respond"):
        return re.sub(r"(?:[，,（(【\[]\s*)?A\d+F\d+(?:[）)】\]])?","",re.split(r"\n\s*###",a.get("brief",""))[0]).strip()
    if role==P and a.get("intent")=="feedback_verify_skill":
        clues=[f["statement"].strip("。") for f in a["findings"]
               if f.get("provenance")=="材料自述" and f.get("state")=="tentative"
               and not f.get("quarantined") and not c.graph.nodes.get(f["id"],{}).get("held")]
        if clues and not valid:
            return "项目说明中有可核对的工作。" +"。".join(clues[:2])+"。写简历前，建议用你负责的代码或演示逐项确认，再写清输入、处理步骤和验证结果。"
    if not valid:return "这一轮先保留材料线索，暂时还缺可直接引用的依据。"
    if role==P:
        use=[f for f in valid if not f.get("provenance")=="参考材料"]
        if not use:return "找到了参考材料，可以用它设计一次实际练习。"
        if a.get("intent")=="profile_overview" and len(use)>1:
            alternative=next((f for f in use[1:] if set(topics(f["statement"]))-set(topics(use[0]["statement"]))),None)
            if alternative:use=[use[0],alternative]
        else:
            use.sort(key=lambda f:("样例数据" in f["statement"] or "示例资料" in f["statement"],"定义" not in f["statement"]))
        short=[re.sub(r"用户编写的|你编写的", "项目中的", f["statement"].rstrip("。")) for f in use[:2]]
        if any("定义" in s for s in short):return "我补查了代码，"+"。".join(short)+"。面试时可以演示一条样例，保留输入、结果和测试日志。"
        line="。".join(short)+"。"
        if any(f.get("state")=="assumed" for f in use[:2]):
            line+=" 这些经历可以用来判断你的学习起点。写进简历时，建议再说明自己具体负责的部分。"
        return line
    if role == I and a.get("outlook"):
        review=a["outlook"]
        cited={r for f in valid for r in f.get("evidence_refs",[])}
        if set(review["refs"]+review["opinions"]) <= cited:
            return review["advice"]+" "+review["reason"]+" 我会关注"+review["signal"]
    if role in (I,J):
        rows=[f for f in valid if f["state"]=="supported" and f.get("quote")]
        if not rows:return "这批资料还缺直接原文，我先把它们放在备查区。"
        if role==I:
            business=[f for f in rows if industry_basis(a,f)]
            if not business:return "这次主要查到招聘侧的工作场景。"+rows[0]["statement"].rstrip("。")+"。可以据此设计练习，产品落地情况还需业务资料确认。"
            rows=business
        first=rows[0]
        other=next((f for f in rows[1:] if set(topics(f["statement"]))-set(topics(first["statement"]))),None)
        lines=[first["statement"]]+([other["statement"]] if other else [])
        if role==I:return "从业务落地看，"+"。".join(x.rstrip("。") for x in lines)+"。建议挑其中一个决策环节，展示正常输入和异常情况的区别。"
        limit=next((x for x in a.get("unresolved",[]) if isinstance(x,str) and re.search("未达到|不足|缺口|未包含|未凑齐|未覆盖",x)), "")
        evidence = "。".join(x.rstrip("。") for x in lines)+"。"
        active_person=[f for source in c.artifacts if source.get("role")==P and not source.get("branch")
                       for f in source.get("findings",[]) if live(c.graph,f.get("id")) and not f.get("boundary")]
        for f in active_person:
            common = set(topics(f["statement"])) & set(topics(first["statement"]))
            if common:
                return evidence+" 你的材料也涉及"+"、".join(sorted(common)[:2])+"，面试时可以用相关经历说明你怎么处理这些任务。"+limit[:80]
        return evidence+limit[:120]
    return clean(a.get("message") or a.get("brief"))
