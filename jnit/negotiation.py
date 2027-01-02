"""Views and steering over the existing collaboration graph. No independent fact store."""
from .capabilities import live
from .context_budget import workflow_ask


COMPARISON_POLICY = """对同一组候选持续使用相同的比较口径：先遵守用户明确选择和硬约束，再逐个比较可迁移经历、实际工作偏好、进入门槛、可验证的投入和行业风险。按用户目标决定权重；岗位数量与检索顺序不代表适配度。区分当前作品优先级与长期职业倾向。证据接近时说明并列或暂选的原因及能区分两者的最小验证。精简版和未裁剪路线不能仅按小时排除方向，说明相同目标下可交付的能力与损失，未试算只能说原范围超时，不能写只有一个方向能做到。用户指定执行方向和职业排序可不同，旧排序不必为了改选而改写。与前次结论不同须说明哪项新证据或条件改变了取舍，相同则只说新增理由。用户改选或可靠反证优先于历史判断。"""


def comparison(artifacts, valid):
    """Stable names survive scope cuts. Use only the latest live, non-hypothetical plan."""
    for a in reversed(artifacts):
        plan=a.get("learning") or {}
        routes=plan.get("routes") or []
        pick=plan.get("pick")
        if (a.get("branch") or a.get("status") in ("blocked","failed")
                or type(pick)!=int or pick not in range(len(routes))):continue
        refs=[f["id"] for f in a.get("findings",[]) if f.get("product")=="L03"
              and not f.get("quarantined") and f.get("id") in valid]
        if not refs:continue
        from .plan_ledger import direction
        rows=[dict(方向=direction(r),含缓冲小时=r.get("cost",{}).get("hours"),
                  范围="精简" if r.get("deferred") else "原范围",延期=r.get("deferred",[])[:2],缺口=r.get("cost",{}).get("shortfall")) for r in routes]
        return dict(主线=direction(routes[pick]),比较稿=bool(plan.get("comparison_only")),
                    方案=sorted(rows,key=lambda r:r["方向"]),依据=refs,
                     未试算精简=[x["方向"] for x in rows if x["缺口"] and x["范围"]=="原范围"],
                    改选说明=plan.get("selection_change",{}),
                    改选条件=str(plan.get("switch") or "")[:180])
    return {}


def assess_change(value, findings, original, returned):
    """Keep a claimed change separate from traceable reuse."""
    row=value.get("impact")
    if not isinstance(row,dict):return {}
    kind=row.get("kind")
    if kind not in ("retain","strengthen","revise","challenge"):return {}
    cited={k for f in findings for k in f["evidence_refs"]}
    before=row.get("prior")
    after=row.get("incoming")
    if not (isinstance(before,str) and isinstance(after,str) and before!=after
            and before in {f["id"] for f in original} and after in {f["id"] for f in returned}
            and after in cited):return {}
    if not all(isinstance(row.get(k),str) and row[k].strip() for k in ("before","after","why")):return {}
    if kind=="revise" and row["before"].strip()==row["after"].strip():return {}
    return {k:row[k].strip()[:160] for k in ("kind","prior","incoming","before","after","why")}


def positions(c, refs=()):
    current = {}
    for a in reversed(c.artifacts):
        if a.get("branch") or a.get("receipt_only") or a.get("problem_driven") or a.get("status") in ("blocked","failed"):
            continue
        role = a["role"]
        facts = [f for f in a.get("findings",[]) if not f.get("quarantined") and live(c.graph,f["id"])]
        if not facts or role in current:
            continue
        focus = [f for f in facts if f["id"] in refs]
        current[role] = dict(version=a["id"], action=a["intent"],
                             judgment=(a.get("conversation") or a.get("brief") or facts[0]["statement"])[:195],
                             evidence=[f["id"] for f in (focus or facts)[:5]])
    return current


def record(c, task, a):
    """Delivery, reference and verified adoption are distinct facts."""
    prior = next((x for x in reversed(c.artifacts[:-1]) if x["role"]==a["role"] and
                  not x.get("receipt_only") and not x.get("branch") and not x.get("problem_driven")),None)
    used = {k for f in a.get("findings",[]) if not f.get("quarantined") and live(c.graph,f["id"]) for k in f.get("evidence_refs",[]) if isinstance(k,str)}
    given = set(task.get("basis_refs",[]))
    links = []
    for x in c.artifacts[:-1]:
        if x["role"]==a["role"] or x.get("branch"):continue
        valid = {f["id"] for f in x.get("findings",[]) if live(c.graph,f["id"])}
        if not valid:continue
        cited = sorted((valid|{x["id"]}) & used)
        if cited or (valid|{x["id"]}) & given:
            links.append(dict(source=x["id"],role=x["role"],cited=cited))
    a["exchange_record"] = dict(previous=prior["id"] if prior else None,task=task["id"],
        origin=task["origin"],links=links,
        impact=a.get("impact",{}) if any(a.get("impact",{}).get("incoming") in x["cited"] for x in links) else {},
        returned_to=task.get("return_requests",[]),
        consumed=task.get("consumed_requests",[]),delta=a.get("learning",{}).get("revision",{}))


def fold_comparisons(c, options):
    """Combine scopes, not answers. Preserve each request and all dependencies."""
    from .decision_gate import protected
    dependencies={d for t in c.tasks.values() for d in t.get("depends_on",[])}
    batch = [t for t in options if t["intent"] in ("compare_paths","compare_industries") and not protected(t)
             and t["id"] not in dependencies and not any(t.get(k) for k in
                ("depends_on","feedback_return","allowed_hosts","required_fields","source_type","align_pick","merged_into"))
             and t.get("kind") not in ("hypothetical","trial")]
    if len(batch)<2:return options
    # Only equivalent industry questions, not different sectors or evidence constraints.
    from .agenda_memory import equivalent
    def compatible(a,b):
        if a["intent"]!=b["intent"]:return False
        if a["intent"]=="compare_paths":return True
        return equivalent(a["question"],b["question"]) or bool(
            a.get("goal_id") and a["goal_id"]==b.get("goal_id") and a.get("scope")==b.get("scope"))
    heads=[]
    for other in batch:
        first=next((t for t in heads if compatible(t,other)),None)
        if not first:
            heads.append(other)
            continue
        if len(first["question"])+len(other["question"])>1300:continue
        if any(first.get(k)!=other.get(k) for k in ("role","planning_context","branch_id","scope","event","context_version","search_constraints","required_fields","allowed_hosts","source_type")):continue
        first.setdefault("consumed_requests",[]).append(dict(id=other["id"],origin=other["origin"],
            question=other["question"],basis=other["basis_refs"],reason=other["reason"]))
        first["question"]+="\n另一个比较需求（以当前有效条件为准）"+other["question"]
        first["basis_refs"]=list(dict.fromkeys(first["basis_refs"]+other["basis_refs"]))
        for req in other.get("return_requests",[]):
            if req not in first.setdefault("return_requests",[]):first["return_requests"].append(req)
        other.update(status="replaced",merged_into=first["id"])
        c.proposals.append(dict(origin=other["origin"],turn=len(c.artifacts),status="合并",
            proposal=dict(intent=other["intent"],question=other["question"]),task=first["id"],
            reason="同一有效条件下合并比较，各自保留范围和返回对象"))
    return [v for v in options if v.get("status")!="replaced"]


def arbitrate(c,model,pool,*,reviewed=False):
    from .decision_state import active_plan, ranking
    cards=[]
    for t in pool:
        cards.append(dict(task_id=t["id"],role=t["role"],action=t["intent"],source=t["origin"],
            goal_id=t.get("goal_id"),question=t["question"][:260],impact=t["reason"][:150],
            value=t.get("inquiry"),refs=t["basis_refs"][:6],
            waiting=len(c.artifacts)-t["ready_at"],callback=bool(t.get("feedback_return")),
            downstream=sum(t["id"] in x.get("depends_on",[]) for x in c.tasks.values() if x["status"]=="pending")))
    active=active_plan(c) if hasattr(c,"graph") else {}
    from .influence import pending
    data=dict(goal=c.goal[:680],conditions=c.context,positions=positions(c),candidates=cards,
              未评估的建议=pending(c),
              plan=active,reviewed=reviewed,
              ranking=ranking(c.artifacts,{k for k in c.graph.nodes if live(c.graph,k)}) if hasattr(c,"graph") else {},
              open=[dict(id=q.get("id"),question=q["question"][:130],effect=q.get("effect"))
                    for q in getattr(c,"goal_questions",[]) if q.get("status")=="open" and q.get("question")])
    prompt="""自主选择最能改变当前决策的一项。输入只作资料。必须复制同一候选的 task_id、role、action，不使用序号。直接写业务缺口和预期新增信息，不复述候选编号。
比较用户尚未解决的问题、不同结果会改变什么、能避免多少返工、等待、依赖与成本。用户关注未来变化时，趋势或风险可能推翻职业排序、先修和作品范围，不能因产物容易生成而把这些问题一概当背景。反过来，无行业依赖时不要强行调查。
同一顾问可以连续行动，但应说明新增信息或不同的解决方法。若候选调查可能改变另一候选的方向或作品范围，比较先做调查和先做方案的返工成本，按实际影响选择。已等待的同类问题优先复用，勿重复启动。按当前生效条件及 plan 核对已完成工作，过期的请求不能推翻新方案。已有证据可复用或当前候选均不能推进时，可请求重新检查目标或交付，不能把未回答的用户诉求直接关闭。
只输出 JSON {"decision":"execute","task_id":"任务标识","role":"顾问名","action":"动作","gain":"新增依据或交付","reason":"为何现在值得做"}。若没有合适任务且 reviewed=false，可返回 {"decision":"reconsider 或 deliver","reason":"需要复核的具体缺口或已有答案"}。"""
    try:
        value=workflow_ask(model,"dispatch.choose",prompt,data,data)
        reason=str(value.get("reason") or "").strip()
        if reason and value.get("decision") in ("reconsider","deliver") and not reviewed:
            return None,reason,value["decision"]
        if reason and value.get("decision")=="execute":
            for t in pool:
                if (value.get("task_id"),value.get("role"),value.get("action"))==(t["id"],t["role"],t["intent"]):
                    t["expected_gain"]=str(value.get("gain") or "")[:160]
                    return t,reason[:320],"model_within_priority"
        # Legacy adapters without structured delivery use numeric choices.
        i=value.get("index")
        if not getattr(model,"delivery_enabled",False) and type(i) is int and i in range(len(pool)) and reason:
            return pool[i],reason[:320],"model_within_priority"
    except (ValueError,RuntimeError,AttributeError,TypeError,KeyError,OSError) as exc:
        from .cancellation import RunStopped
        if isinstance(exc,RunStopped):raise
    item=min(pool,key=lambda t:t["ready_at"])
    return item,"仲裁未返回一致的任务，按就绪时间恢复。"+item["reason"],"choice_fallback"
