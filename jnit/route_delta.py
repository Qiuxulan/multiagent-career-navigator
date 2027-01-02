"""Reuse compatible comparisons; invalidate only the changed part."""
from .context_budget import workflow_ask


def compare_delta(model, old, task, data, limits):
    from .learning import normalize, clean, reprice, compute, snapshot
    context=dict(task=task, budget=limits, before=snapshot(old),conditions=data.get("补充条件",""),
                 evidence=data.get("上游依据",[])[:10],actions=data.get("允许的后续动作",{}))
    prompt="""根据比较范围判断变化，只返回 JSON。相同输入保留全部估时、共享任务、项目和方向。对比新增方向时只给新增路线的专属任务，公共部分不重复计算。若必须改变已有路线的具体训练内容或原基础失效，选择 rebuild，说明原因。纯偏好或依据增强不构成重建。answer 回应具体差异与长期代价，不重述总排序；不得遗漏用户明确要求的方向。允许提出有依据的协作请求。
{"answer":"判断和理由","mode":"reuse/add/rebuild","pick":0,"dispatch_proposals":[],"routes":[{"name":"仅新增方向","goal":"目标","risk":"局限","project":"项目","tasks":[{"name":"任务","hours":[学习时数,开发时数,测试时数,文档时数],"output":"交付件","gate":"可复验标准","fail":"补救"}]}]}。pick 为合并后路线索引，从0开始。"""
    change=workflow_ask(model,"path.review",prompt,context,context)
    mode=change.get("mode")
    if mode not in ("reuse","add") or not clean(change.get("answer")):return None
    plan=reprice(old,limits)
    names={r["name"] for r in plan["routes"]}
    if mode=="add":
        raw=change.get("routes")
        if not isinstance(raw,list) or not raw or len(raw)>4:return None
        additions=normalize(dict(routes=raw,skills=old["skills"]),data,limits)["routes"]
        for route in additions:
            if route["name"] in names:return None
            names.add(route["name"])
            for n,t in enumerate(route["tasks"],1):t["id"]="R%dT%d"%(len(plan["routes"]),n)
            route["cost"]=compute(plan["shared"]+route["tasks"],limits)
            plan["routes"].append(route)
    elif change.get("routes"):return None
    pick=change.get("pick")
    if type(pick)==int and pick in range(len(plan["routes"])):plan["pick"]=pick
    plan["dispatch_proposals"]=[x for x in (change.get("dispatch_proposals") or []) if isinstance(x,dict)]
    plan["summary"]=clean(change["answer"],500)
    plan["changes"]=[plan["summary"]]
    return plan


def describe(old, plan):
    def identity(route):
        return route.get("original_name") or route["name"]
    previous={identity(r):r for r in (old or {}).get("routes",[])}
    unchanged=[]
    changed=[]
    added=[]
    for r in plan["routes"]:
        prior=previous.pop(identity(r),None)
        if not prior:
            added.append(r["name"])
        elif old["shared"]==plan["shared"] and prior["tasks"]==r["tasks"] and prior["cost"]==r["cost"]:
            unchanged.append(r["name"])
        else:
            changed.append(dict(name=r["name"],before=prior["cost"]["hours"],after=r["cost"]["hours"]))
    return dict(kept=unchanged,changed=changed,added=added,removed=list(previous),
                previous_pick=identity(old["routes"][old["pick"]]) if old else None,
                current_pick=identity(plan["routes"][plan["pick"]]),
                budget_changed=bool(old and old["budget"]!=plan["budget"]),
                detailed=not plan.get("comparison_only"))


def review_choice(plan, change, dispatch):
    """Changing a recommendation needs a reason. A UI selection takes precedence."""
    from .plan_ledger import direction
    previous=plan["pick"]
    selected=dispatch.get("align_pick",change.get("pick"))
    if type(selected)!=int or selected not in range(len(plan["routes"])) or previous==selected:
        return previous
    reason=change.get("change_basis")
    if not dispatch.get("cooperative") or "align_pick" in dispatch:
        return selected
    if not isinstance(reason,str) or not reason.strip():
        plan["changes"].append("排期复核未说明改选依据，沿用此前方向。")
        # Edits generated for the other option must not be applied to the current one.
        change.clear()
        return previous
    plan["selection_change"]=dict(previous=direction(plan["routes"][previous]),
                                  current=direction(plan["routes"][selected]),reason=reason.strip()[:240])
    return selected


def commitment(text, plan):
    """A present decision may be followed by a retrospective question."""
    import re
    if not plan or not plan.get("routes"):return None
    if re.search(r"如果|假如|假设|要是|暂不|还没|未确定|并非|没决定|没说|有人说|你说|同学说|不确定|并不|不是|听说|他说|她说|之前说|上次说|[“”「」]",text):return None
    found=set()
    for part in re.split(r"[，。！？；,;!?\n]",text):
        if re.search("之前|当时|以前|曾经|能否|是不是|要不要|是否|考虑一下|可以吗|怎么样|合适吗|为什么|建议我|会不会",part):continue
        decision=re.search(r"^\s*(?:我|现在|本次|这次|目前)?(?:现在|本次|这次|目前|已经|最终|接下来|决定|确定|确认|就|要){0,6}(?:只准备|只做|只考虑|主攻|选定|决定选|改做|转做|转向|专注于|改为|只投|只选|就选|改选|定为|改成|决定走|决定做|选了)",part)
        if not decision or part.rstrip().endswith(("吗","呢")):continue
        target=part[decision.end():].strip()
        for i,r in enumerate(plan["routes"]):
            name=r.get("original_name") or r.get("name")
            if name and len(name)>=2 and re.fullmatch(re.escape(name)+r"(?:这个|这条|相关)?(?:方向|路线|岗位|岗)?(?:了|吧)?",target,re.I):
                found.add(i)
    if len(found)==1:return found.pop()
    return None
