"""Interpret approved user updates separately from factual evidence."""
import re
from copy import deepcopy

P, J, I, L = "个人分析", "职业匹配", "行业分析", "学习规划"
TOPICS = {
    "推荐系统": r"推荐系统|搜索推荐|推荐算法|个性化推荐|商品推荐|权益推荐|内容推荐|单品推荐|搜推|召回|精排|推荐项目|推荐方向|职位推荐|岗位推荐|推荐模型|排序指标|Top[- ]?N|矩阵因式分解",
    "智能体": r"大模型|智能体|RAG|Agent(?![a-zA-Z])|LLM(?![a-zA-Z])|知识库问答|工具调用|检索增强",
    "数据分析": r"数据分析|商业分析|BI分析",
    "后端": r"后端|后台开发",
    "数据工程": r"数据工程|数仓|数据开发",
}
STOP = r"不再追问|别再问|不用再问|别问|停止追问|不要再问|不用问"
SKIP = r"暂不以|暂不纳入|不纳入|不用考虑|不再考虑|先不考虑|先不管|暂时不管|先搁置|先放一放|忽略|不要算|别算|暂不考虑|排除|取消|不再评估|先跳过|不用管|暂缓评估|不要考虑|不计入|暂时不考虑|不想做"
RESTORE = r"重新纳入|恢复考虑|恢复评估|重新考虑(?:此前|之前|刚才)?(?:排除|忽略|剔除)的|重新计入|取消排除|不要忽略|不要排除"
PREFER = r"更喜欢|更倾向|偏好|更想|优先考虑|比较喜欢|比较倾向|更感兴趣|兴趣更大|优先级更高|更看重"
MATERIAL = r"材料|代码|分工|贡献|自述|经历|报告|文件|项目|证据|实验|作业|记录|测试结果"


def topics(s):
    return [name for name, pattern in TOPICS.items() if re.search(pattern,s,re.I)]


def instruction(text):
    """An unavailable artifact doesn't cancel a career option."""
    if re.search("为什么|如果|假设|假如|是不是应该|要不要|能不能解释",text[:10]):
        return None
    key = next((k for k,t in (("restore",RESTORE),("mute",STOP),("exclude",SKIP),
                ("preference",PREFER)) if re.search(t,text)),None)
    if not key or re.search("取消暂停|取消自动|取消私聊",text):
        return None
    clause = next((v for v in re.split("[；。！？\n]",text)
                   if re.search(dict(restore=RESTORE,mute=STOP,exclude=SKIP,preference=PREFER)[key],v)),text)
    names = topics(clause) or topics(text)
    name = names[0] if names else ""
    if len(names)>1:
        match=re.search(dict(restore=RESTORE,mute=STOP,exclude=SKIP,preference=PREFER)[key],clause)
        if match:
            after=topics(re.split("[，,。；]",clause[match.end():])[0])
            name=after[0] if after else (topics(clause[:match.start()]) or names)[-1]
    if not name:
        match=re.search(r"([\w-]{2,18})(?:的)?(?:方向|项目|材料|代码)",clause)
        name=re.sub(r"^(?:请|把|先|暂时|暂不|不再|忽略|排除|取消|不考虑|我想)+","",match[1]) if match else ""
    if key=="exclude" and not name and not re.search(MATERIAL+"|这个|这项|这部分",clause):return None
    if key=="exclude":
        if re.search(r"(?:不考虑|排除|取消|放弃|不想做|不再做).{0,12}(?:方向|职位|岗位|职业)",clause) or (name and not re.search(MATERIAL,clause)):
            key="remove_direction"
        elif not name:
            key="clarify_scope"
    if key=="mute" and not name:
        name=next((x for x in ("时间","到岗","分工","成绩","学历","实习时长","姓名","学校") if x in clause),"")
    return dict(kind=key,topic=name)


def matches(topic,text):
    return bool(topic and re.search(TOPICS.get(topic,re.escape(topic)),text,re.I))


def effective(events):
    current={}
    for e in events:
        k=e["kind"]
        if k in ("direction","preference"):
            current={key:v for key,v in current.items() if key[0]!="preference"}
        if k not in ("exclude","remove_direction","mute","restore","preference"):continue
        name=e.get("topic","")
        if k=="restore":
            for key in list(current):
                if name and key[1]==name:current.pop(key)
        else:
            current[("preference" if k=="preference" else k,name)]=e
    return list(current.values())


def suppress(receipts,question):
    for e in effective(receipts):
        name=e.get("topic","")
        if e["kind"]=="exclude":
            if re.search("偏好|优先投递|想投|更希望|更感兴趣|倾向于",question) and not re.search("分工|代码|模块|项目名称",question):continue
            if protected(name,question) or any(alias.lower() in question.lower() for alias in e.get("project_aliases",[])):return True
        elif e["kind"] in ("mute","remove_direction") and matches(name,question):
            return True
    return False


def protected(topic,s):
    # Keep the course specification and external facts. Suppress project-specific achievements.
    if not matches(topic,s):return False
    if topic=="推荐系统" and matches("智能体",s) and not re.search("推荐项目|推荐系统|推荐算法|精排|搜索推荐|岗位推荐",s):
        return False
    if re.search(r"实验要求|课程要求|任务书|实验三要求|该课程|作业要求",s) and not re.search("自述|我负责|本人负责",s):
        return False
    return True


def affected_project(graph, finding, event):
    """A shared technical term (e.g. recall) cannot override the folder of origin."""
    topic=event.get("topic","")
    if not topic:return False
    text=finding["statement"]
    paths=[graph.nodes.get(k,{}).get("path") or "" for k in graph.trace(finding["id"])] if graph else []
    folders={part for path in paths for part in path.replace("\\","/").split("/") if re.match(r"^(?:\d+[_ -]*)?(?:课程|项目)[_ -]+",part)}
    projects=[s for s in folders if "项目" in s]
    if folders and not projects:return False
    if projects:
        matched=[s for s in projects if matches(topic,s)]
        if matched:
            aliases=event.setdefault("project_aliases",[])
            for alias in re.findall(r"[a-zA-Z][a-zA-Z0-9-]{4,}", " ".join(matched)):
                if alias not in aliases:aliases.append(alias)
            return True
        if any(topics(s) for s in projects):return False
    if topic=="推荐系统" and re.search("召回",text) and not re.search("推荐|搜推|精排|排序指标|Top[- ]?N",text,re.I):
        return False
    return protected(topic,text)


def notice(ev):
    name=ev.get("topic") or "所提部分"
    return dict(
        exclude=f"按用户要求暂不以{name}项目材料评价个人能力，暂停追问相关代码与分工。仍保留课程要求和岗位比较，缺少材料不等于能力不足。",
        remove_direction=f"按用户要求从本次候选方向与排期中移除{name}。",
        mute=f"停止追问{name}，相关未知项继续保留，不作负面推断。",
        restore=f"恢复评估{name}，重新核查可用依据。",
        preference="已将新偏好作为选择依据，偏好不等于能力证明。",
        clarify_scope="请确认要忽略的是哪份材料还是整个方向。确认前保留当前建议。"
    ).get(ev["kind"],"")


def prepare(c, ev):
    """Retire only affected statements plus actual dependants. Preserve the archive."""
    if ev["kind"] not in ("exclude","remove_direction","restore","preference","mute"):return
    name=ev.get("topic","")
    ev["boundary"]=notice(ev)
    if ev["kind"]=="exclude":
        from .publication import FINAL
        prior=next((a for a in reversed(c.artifacts) if a["intent"] in FINAL and a.get("findings")),None)
        if prior:
            ev["prior_unranked"]=bool(re.search("暂不排序|不分主次|并列|暂缓排序",prior["findings"][0]["statement"][:48]))
    for a in c.artifacts:
        for f in a["findings"]:
            if f["state"]=="superseded":continue
            if ev["kind"]=="restore" and a.get("scope_topic")==name:
                ev["retired"].append(f["id"])
            elif (ev["kind"] in ("exclude","remove_direction") and a["role"]==P and
                  not f.get("boundary") and affected_project(getattr(c,"graph",None),f,ev)
                  and not re.search("课程材料|参考资料",str(f.get("provenance","") or getattr(c,"graph",None) and c.graph.nodes.get(f["id"],{}).get("provenance","")))):
                ev["retired"].append(f["id"])
    for task in c.tasks.values():
        if task.get("event") or task["status"] not in ("pending","retry_wait"):continue
        if ev["kind"] in ("exclude","remove_direction") and task["role"]==P and protected(name,task['question']):
            task["status"]="replaced"
            task["replaced_by"]=ev["id"]


def policy_reply(t):
    from .agents import Reply
    line=notice(t)
    a=dict(brief=line,scope_topic=t.get("topic"),status="done",changes=[line],
           findings=[dict(statement=line,state="assumed",boundary=True,evidence_refs=[t["event"]])])
    if t["kind"]=="clarify_scope":
        a["clarify"]=dict(question=line,reason="避免误删已有材料或方向")
    return Reply(answer=line,artifact=a)


def update_plan(old, active):
    """Revise dependent exercises without pretending old results were reproduced."""
    from .learning import reprice
    p=deepcopy(old)
    changed=[]
    for e in active:
        topic=e["topic"]
        if e["kind"]=="remove_direction":
            prior=p["routes"][p["pick"]]
            p["routes"]=[r for r in p["routes"] if not matches(topic,r["name"])]
            if not p["routes"]:return None
            p["pick"]=p["routes"].index(prior) if prior in p["routes"] else 0
            p["resources"]=[r for r in p["resources"] if not matches(topic,str(r.get("title","")))]
            changed.append(notice(e))
        if e["kind"]!="exclude":continue
        aliases=[s.lower() for s in e.get("project_aliases") or []]
        retired=set(e.get("retired") or [])
        def named(value):
            return any(name in str(value).lower() for name in aliases)
        def scrub(job):
            refs=job.get("refs",[])
            job["refs"]=[r for r in refs if r not in retired]
            if not named(job) and len(job["refs"])==len(refs):return
            for key,fallback in {
                "name":"独立样例验证 "+str(job.get("id","")),
                "gate":"以未搁置的材料或新样例给出可复现命令、基线和结果对照，说明个人贡献边界。",
                "output":"独立样例、运行步骤与结果记录",
                "fail":"改用新建的最小样例复测",
                "basis":"原时间上限不变，练习不依赖已搁置的项目",
            }.items():
                if named(job.get(key,"")):
                    clauses=[x for x in re.split(r"[，；。]",job[key]) if x and not named(x)]
                    job[key]="，".join(clauses)+"。" if key=="gate" and clauses and len("".join(clauses))>10 else fallback
            if len(job["refs"])!=len(refs):
                job["basis"]="使用未搁置的材料或独立新样例，保留练习时长上限。"
        for item in p.get("shared",[]):scrub(item)
        for route in p["routes"]:
            for item in route["tasks"]:scrub(item)
            if named(route.get("project","")):route["project"]="另用可公开复现的独立样例，保留相同验收目标。"
            if not matches(topic,route["name"]):continue
            plan="仅作备选练习。用公开示例或新建的小样本完成最小基线，记录输入、输出与失败样例，不依赖已搁置的项目。"
            if re.search("原有|原项目|已有|现有|原代码|找回|口播稿|原指标|原结果|0\\.\\d{2,}",route.get("project","")):
                route.update(project=plan)
            route.update(risk="本方向只作练习比较，原有项目暂不参与能力评估。")
            for job in route["tasks"]:
                if re.search(r"原有|原项目|已有|原始|现有|原代码|找回|口播稿|原指标|原结果|本人代码|降至|下降|0\.\d{2,}",str(job)):
                    job.update(name=topic+"独立基线练习 "+job["id"],output="独立样例、运行命令与对照结果",
                               gate="他人可使用新样例复跑并核对输出，不使用原项目材料",
                               fail="缩减为一条可运行用例，记录失败步骤",basis="保留原练习时间上限，按新样例验收",refs=[])
            changed.append(notice(e))
        for skill in p.get("skills",[]):
            if named(skill) or retired.intersection(skill.get("refs",[])) or matches(topic,skill.get("name","")+" "+skill.get("why","")):
                skill.update(state="先测",why=notice(e),refs=[],diagnose="用新样例独立验证")
    p.update(summary="沿用未受影响的任务与工时。"+"".join(changed),
             changes=changed or ["受影响材料未作为排期前提，保留现有任务。"],
             switch="出现新的可复现实绩且符合目标岗位要求时再比较。材料缺失本身不触发改选。")
    return reprice(p,p["budget"])


def evidence_notes(c):
    from .capabilities import live
    return {role:[dict(id=k,判断=v['statement'][:125],性质=v.get("provenance") or v["state"])
              for k,v in c.graph.nodes.items() if v.get("role")==role and live(c.graph,k)][-7:]
            for role in [P,J,I,L]}


def audit(result):
    """Map feedback to surviving claims, independently of whether the ranking changed."""
    co=result["coordination"]
    report=result["report"]
    nodes=co["evidence"]["nodes"]
    ledger=co["artifacts"]
    from .publication import FINAL
    end=next((a for a in reversed(ledger) if a["intent"] in FINAL),None)
    searches = {e["id"] for e in result.get("feedback",[]) if e.get("kind") in ("lookup","eligibility")}
    def depends(ref, target, seen):
        if ref==target:return True
        if ref in seen:return False
        seen.add(ref)
        n=nodes.get(ref,{})
        if n.get("kind")=="artifact" or n.get("held") or n.get("superseded_by") or n.get("state") in ("superseded","withdrawn","rejected","stale"):return False
        # A search request triggers an investigation, but is never proof of a job fact.
        if (target in searches and n.get("triggered_by")==target and
                n.get("state")=="supported" and n.get("source") and not n.get("superseded_by")):
            return True
        return any(depends(i,target,seen) for i in n.get("refs",[])+n.get("conditions",[]))
    for ev in result.get("feedback",[]):
        ev["adopted_by"]=[f["id"] for f in (end or {}).get("findings",[]) if depends(f["id"],ev["id"],set())]
        ev["applied_to"]=[a["id"] for a in ledger if a.get("event")==ev["id"]]
        ev["actual_roles"]=list(dict.fromkeys(t["role"] for t in result["turns"]
                                if t["dispatch"].get("event")==ev["id"])) or ev.get("actual_roles",[])
        if ev.get("target"):
            ev.setdefault("delivery",{}).update(target=ev["target"],received=ev["id"],turns=[v["turn"] for v in ev["actions"] if v["role"]==ev["target"]])
        if not ev["actions"]:continue
        kind=ev["kind"]
        used=bool(ev["adopted_by"])
        if kind=="preference" and end and end.get("council") and end["council"].get("preference_id")!=ev["id"] and not used:
            ev["status"]="偏好已记录，未用于本次排序"
        if kind in ("lookup","eligibility") and used:
            ev["status"]="补查结果已引用"
        if kind in ("lookup","eligibility") and not used and ev["status"] in ("已采用","补查结果已引用"):
            ev["status"]="已补查，未改变排序依据"
        gaps=[a["search_trace"]["quota"] for a in ledger if a.get("event")==ev["id"] and a.get("search_trace",{}).get("quota")]
        if gaps:
            ev["status"]="已补查，分组数量待核对"
        if kind=="history":ev["impact"]="回顾历次合议，没有更改既有计划。"
        elif kind=="explore":ev["impact"]="新增方向独立比较，现行计划保持不变。"
        elif kind=="discussion" and not used:ev["impact"]="已补充各方意见，未替换正式决策依据。"
        elif kind=="preference" and not used:ev["impact"]="尚未与当前路线唯一对应，未据此确认投递顺序。"
        elif ev.get("clarification") and not ev.get("retired_by"):ev["impact"]=ev["clarification"]
        elif kind=="question":ev["impact"]="仅答疑，未更新评估范围。"
        elif ev["kind"] in ("mute","clarify_scope"):ev["impact"]=notice(ev)
        else:
            ev["impact"]=(notice(ev)+" " if notice(ev) else "")+("最终引用 "+"、".join(ev["adopted_by"]) if ev["adopted_by"] else "已处理，尚无最终判断直接或间接采用。")
    report["feedback"]=deepcopy(result.get("feedback",[]))
    report["review_log"]=[{k:q.get(k) for k in ("id","origins","target","reason","decision","status","result","closed_at")}
                          for q in co["evidence"]["issues"]]
    report["coverage"]=co.get("coverage",{})
    if not end or (result.get("turns") and all(
            t.get("dispatch",{}).get("op")=="respond" for t in result["turns"])):return
    for section in report["sections"]:
        if section["role"]==J:
            # Limits carried from older discoveries must not reopen a waived evidence request.
            muted=[v for v in effective(result.get("feedback",[])) if v["kind"] in ("exclude","mute")]
            section["limitations"]=[s for s in section["limitations"]
                                   if not (re.search("项目|分工|材料|代码|提交记录|贡献",s) and suppress(muted,s))]
        if section["role"]==P:
            limits=[s for s in section["limitations"] if not suppress(result.get("feedback",[]),s)]
            plan=next((a["learning"] for a in reversed(ledger) if a.get("learning",{}).get("routes")),{})
            if {"weekly","weeks"}<=set(plan.get("budget",{}).get("confirmed",[])):
                limits=[re.sub("、?(?:每周)?可投入时间|、?学习时间预算","",s) if re.search("缺少|待补|尚缺",s) else s for s in limits]
            section["limitations"]=[s for s in limits if s.strip("。 ，、") not in ("缺少","待补","尚缺","")]
        if section["role"]==L:
            switch=next((f for f in end["findings"] if re.search("改选|重新比较|重新评估",f["statement"]) and
                         not nodes.get(f['id'],{}).get('held') and f['state']!='superseded'),None)
            if switch:section["data"]["switch"]=switch["statement"]
