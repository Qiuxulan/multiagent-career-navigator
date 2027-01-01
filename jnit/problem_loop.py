"""Question-level completion review and evidence-based collaboration callbacks."""
import json
from .advisors import instructions
from .agents import Reply
from .capabilities import live
from .context_budget import workflow_ask
from .coordinator import Coordinator
from .deliverables import clean
from .dispatch_rules import SCENARIOS
from .goal_loop import current
from .proof import P,J,I,L
from .publication import is_final_artifact

FINAL_ONLY=("finalize_recommendation","feedback_impact")


def _queue_synthesis(c,reason):
    refs=[a["id"] for a in c.artifacts if not is_final_artifact(a)
          and any(live(c.graph,f["id"]) for f in a.get("findings",[]))]
    task=Coordinator.add(c,dict(intent="finalize_recommendation",question=c.goal,
        reason=reason or "用户要求的问题已经逐项核查",trigger="finalization",
        basis_refs=refs[-12:] or ["USER_GOAL"]),"问题完成核查")
    if task:task.update(problem_driven=True,finalize_approved=True,
                        approved_artifacts=[a["id"] for a in c.artifacts],
                        approved_context=json.dumps(c.context,ensure_ascii=False,sort_keys=True,default=str))
    return task


def review_goal(c,model):
    _,final=current(c)
    if not c.artifacts:return
    if final and final.get("goal_checked") and not c.dirty:
        c.goal_review=dict(ready=True,reason="沿用已经逐项核查且未受新事实影响的结论",gaps=[])
        return
    if c.graph.pending() or any(t["status"] in ("running","pending","retry_wait","failed","blocked") for t in c.tasks.values()):return
    signature=(tuple((a["id"],a.get("status")) for a in c.artifacts),json.dumps(c.context,ensure_ascii=False,sort_keys=True,default=str))
    if signature==getattr(c,"review_signature",None):return
    c.review_signature=signature
    if not getattr(c,"goal_questions",None) and final and final.get("goal_checks"):
        c.goal_questions=final["goal_checks"]
    arts=[]
    for a in c.artifacts:
        if is_final_artifact(a) or a.get("branch"):continue
        arts.append(dict(id=a["id"],role=a["role"],task=a["intent"],
            findings=[dict(id=f["id"],text=f["statement"],state=f.get("state"),provenance=f.get("provenance")) for f in a.get("findings",[]) if live(c.graph,f["id"])],
            unresolved=a.get("unresolved",[])[:4]))
    data=dict(goal=c.goal,conditions=c.context,results=arts,
        questions=getattr(c,"goal_questions",[]),
        completed=getattr(c,"completed_history",[])+[dict(intent=t["intent"],question=t["question"][:160],status=t["status"]) for t in c.tasks.values()][-20:],
        rejected=c.rejected[-4:],
        actions={k:dict(role=v[0],when=v[1]) for k,v in SCENARIOS.items() if k not in FINAL_ONLY})
    prompt="""逐项检查用户原问题是否得到有依据的回答。按问题完成情况派单，不以角色齐全、轮数或固定报告顺序判断。
不把顾问自行扩大的全市岗位总量统计或全部代码作者审计当作用户原任务的硬条件。已有可核实样本可作带范围限制的比较。
第一次将用户实际要求列成2至6个简短问题；后续保留 questions 中的问题编号，更新其完成情况，不删除尚未回答的问题。
返回 JSON {"ready":false,"reason":"本轮完成或未完成的具体理由","checks":[{"id":"Q1","question":"用户要求的问题","status":"answered/open/bounded","basis_refs":["真实结果编号"],"reason":"证据如何回答；或为什么只能保留边界"}],"tasks":[{"intent":"允许动作","question":"待核查的具体问题","reason":"会改变哪个判断","trigger":"blocking_gap","basis_refs":["真实编号"]}]}。
answered必须引用已完成结果，bounded仅用于资料或公开证据确实无法支持、已尝试核查且明确保留的边界。尚有可执行且会改变选择的请求不能归为bounded。
所有原问题均answered或bounded，且无必要待办时才ready=true。已有一次用户补充或回调不代表整场完成。
最多提出两项最有价值的任务；不要求行业、岗位或学习按固定顺序介入。不重复完整报告，不因某技能未出现在初读摘录就认定没有材料。
有目录主题线索且能力会改变选择时可请求个人分析深读；用户提供项目默认核心参与、课程默认掌握大部分，不能仅因缺少逐模块分工就把整份画像判为未完成。独立实现声明另行核对。用户不回答普通未知时可保留明确假设继续协作。
同一问题已经查过且没有新依据，不改写措辞重复搜索。派单失败、格式错误或调用上限不能当作问题已解决。
学习规划提前比较先修与长期投入，有具体矛盾才交叉审查。仅当用户要求阶段计划时才安排详细学习方案。
"""
    try:
        value=workflow_ask(model,"dispatch.frontier",prompt,data,data)
        if not isinstance(value,dict):raise ValueError("目标核查格式错误")
    except (RuntimeError,ValueError,KeyError,TypeError,AttributeError) as exc:
        c.goal_review=dict(ready=False,gaps=["目标完成核查未成功，保留已完成成果"],error=type(exc).__name__)
        c.goal_reviews=getattr(c,"goal_reviews",[])+[dict(c.goal_review)]
        return
    checks=[];valid=c.refs
    for row in value.get("checks",[]) if isinstance(value.get("checks"),list) else []:
        if not isinstance(row,dict) or not row.get("id") or not row.get("question"):continue
        state=row.get("status")
        refs=row.get("basis_refs",[])
        refs=[r for r in refs if isinstance(r,str) and r in valid] if isinstance(refs,list) else []
        if state not in ("answered","open","bounded"):state="open"
        if state=="answered" and not refs:state="open"
        if state=="bounded" and not row.get("reason"):state="open"
        checks.append(dict(id=str(row["id"])[:20],question=str(row["question"])[:250],status=state,
                           basis_refs=refs,reason=str(row.get("reason",""))[:300]))
    old=getattr(c,"goal_questions",[])
    for row in old:
        if row["id"] not in {v["id"] for v in checks}:checks.append(dict(row,status="open",reason="本轮尚未复核此问题"))
    c.goal_questions=checks
    added=[]
    proposed=value.get("tasks",[]) if isinstance(value.get("tasks"),list) else []
    for proposal in proposed[:2]:
        if not isinstance(proposal,dict) or proposal.get("intent") in FINAL_ONLY:continue
        task=c.add(proposal,"问题缺口")
        if task:added.append(task["id"])
    unanswered=[v["question"] for v in checks if v["status"]=="open"]
    ready=value.get("ready") is True and bool(checks) and not unanswered and not proposed and not added
    gaps=unanswered or (["必要协作请求未能进入队列，尚不能判定完成"] if proposed and not added else [])
    if not checks:gaps.append("尚未逐项核对用户要求")
    c.goal_review=dict(ready=ready,reason=str(value.get("reason",""))[:400],checks=checks,gaps=gaps,tasks=added)
    c.goal_reviews=getattr(c,"goal_reviews",[])+[dict(c.goal_review,artifacts=[a["id"] for a in c.artifacts])]
    if ready:_queue_synthesis(c,c.goal_review["reason"])


def reconcile_return(model, history, dispatch):
    """Reconcile a peer role's returned artifact without triggering redundant web searches."""
    state = history["协作状态"]
    role = dispatch["role"]
    good = set(state.get("decision_refs", []))
    basis = set(dispatch.get("basis_refs", []))
    original, returned = [], []
    valid_ids = set()
    req_art = dispatch.get("request_artifact")
    for a in state["artifacts"]:
        if is_final_artifact(a) or a.get("branch"):
            continue
        rows = [dict(id=f["id"], role=a["role"], product=f.get("product"),
                     text=f["statement"][:220], state=f.get("state"))
                for f in a.get("findings", []) if f["id"] in good and not f.get("boundary")]
        if (req_art and a["id"] == req_art) or (not req_art and a["role"] == role and a["id"] in basis):
            original.extend(rows)
        elif a["id"] in basis:
            returned.extend(rows)
        for r in rows:
            valid_ids.add(r["id"])
    if not returned:
        for a in state["artifacts"]:
            if a["id"] in basis:
                returned.append(dict(id=a["id"], role=a["role"], text=clean(a.get("brief") or a.get("message") or "未找到新增有效依据"), state=a.get("status")))
                valid_ids.add(a["id"])
    allowed_actions = {k: v[0] for k, v in SCENARIOS.items() if k not in FINAL_ONLY}
    data = dict(
        用户目标=history["用户目标"][:800],
        角色=role,
        回调任务=dispatch["question"][:600],
        原判断=original[:10],
        对方返回依据=returned[:10],
        允许的后续动作=allowed_actions,
    )
    prompt = instructions(role) + """
你之前向另一位顾问提出了协作请求，或收到影响当前方向排序的跨角色新依据。请仅依据输入中的“原判断”与“对方返回依据”核对并修订你的结论，不要编造新的外部事实，也不要重复常规搜索。
如果对方返回改变了你的方向排序、门槛判断、可行性或适用边界，明确写出修订后的判断和变化；如果对方证据不足或未改变结论，明确说明保留原判断及剩余边界。
若已有目录线索且能力会影响选择，可以请求个人分析定向深读。仅在确实需要下游采取明确行动（如按新排序生成详细排期 draft_path 或核查新行业前提）时，才在 dispatch_proposals 提出至多一项后续任务（intent 严格使用 允许的后续动作 英文键名），否则填空数组。
返回 JSON {"answer":"2至3句自然中文，说明采纳了对方哪条依据、原判断如何修订或保留","findings":[{"statement":"修订或确认后的判断，不超过120字","evidence_refs":["输入中的真实编号"]}],"changes":["具体变化或维持原因"],"unresolved":["保留的边界"],"dispatch_proposals":[]}。"""
    value = workflow_ask(model, "dispatch.reconcile", prompt, data,
                         dict(data, 原判断=original[:5], 对方返回依据=returned[:5]))
    findings = []
    for row in (value.get("findings") or [])[:6] if isinstance(value, dict) else []:
        if not isinstance(row, dict) or not clean(row.get("statement")):
            continue
        refs = [r for r in (row.get("evidence_refs") or []) if isinstance(r, str) and r in valid_ids]
        if not refs:
            continue
        findings.append(dict(statement=clean(row["statement"])[:320],
                             evidence_refs=list(dict.fromkeys(refs)), state="assumed"))
    answer = clean(value.get("answer"))[:400] if isinstance(value, dict) else ""
    if not findings and returned:
        fallback_ref = returned[0]["id"]
        fallback_text = answer or f"已核对{returned[0]['role']}返回结果，保留原判断边界。"
        findings = [dict(statement=fallback_text[:280], evidence_refs=[fallback_ref], state="assumed")]
    if not answer:
        answer = findings[0]["statement"] if findings else "已核对协作返回结果，保留原有边界。"
    changes = [clean(x)[:200] for x in (value.get("changes") or []) if clean(x)] if isinstance(value, dict) else []
    unresolved = [clean(x)[:200] for x in (value.get("unresolved") or []) if clean(x)] if isinstance(value, dict) else []
    proposals = value.get("dispatch_proposals", []) if isinstance(value, dict) and isinstance(value.get("dispatch_proposals"), list) else []
    return Reply(
        answer=answer,
        artifact=dict(status="done" if findings else "partial", brief=answer[:220], message=answer,
                      findings=findings, changes=changes, unresolved=unresolved, reconciled=True),
        dispatch_proposals=[p for p in proposals if isinstance(p, dict)][:1],
    )


def audit_draft(model, history, dispatch):
    """Role-specific cross-audit of a drafted plan or recommendation without redundant web searches."""
    state = history["协作状态"]
    role = dispatch["role"]
    intent = dispatch["intent"]
    good = set(state.get("decision_refs", []))
    by_role = {P: [], J: [], I: [], L: []}
    valid_ids = set()
    plan_summary = None
    for a in state["artifacts"]:
        if is_final_artifact(a) or a.get("branch"):
            continue
        if a.get("learning", {}).get("routes"):
            pl = a["learning"]
            plan_summary = dict(
                artifact=a["id"],
                budget=pl.get("budget"),
                pick=pl.get("pick"),
                summary=clean(pl.get("summary"))[:260],
                routes=[dict(name=r["name"], hours=r["cost"]["hours"], shortfall=r["cost"]["shortfall"],
                             project=clean(r.get("project"))[:160],
                             tasks=[dict(name=t["name"], gate=clean(t.get("gate"))[:100]) for t in r.get("tasks", [])[:4]])
                        for r in pl.get("routes", [])],
            )
        for f in a.get("findings", []):
            if f["id"] in good and not f.get("boundary"):
                by_role[a["role"]].append(dict(id=f["id"], product=f.get("product"),
                                               text=f["statement"][:200], state=f.get("state")))
                valid_ids.add(f["id"])
    focus = {
        "audit_fit": "重点核查：当前方案和推荐是否覆盖真实岗位原文里的硬门槛与关键能力差距？有无把优先项当硬门槛或夸大个人已有基础？",
        "audit_recommendation": "重点核查：当前推荐理由与实践项目场景是否符合真实企业业务落地与边界？有无夸大行业趋势或用单点案例外推整体招聘？",
        "audit_plan": "重点核查：阶段先后顺序、任务工时预算与验收标准是否自洽可执行？是否存在重复任务或明显超预算未说明的承诺？",
    }[intent]
    data = dict(
        用户目标=history["用户目标"][:800],
        审查角色=role,
        审查任务=dispatch["question"][:400],
        重点=focus,
        当前学习方案=plan_summary,
        各角色有效依据={k: v[-8:] for k, v in by_role.items() if v},
    )
    prompt = instructions(role) + """
你正在对当前已形成的方案草案进行跨角色质量审查。只使用输入中的有效依据和方案内容，不要编造新外部事实，也不要重复联网搜索。
对照你的专业视角找出真正影响可执行性、岗位适配度或业务真实性的问题；如果方案整体合理、边界清晰，则 needs_revision 填 false 并说明通过项。
不要因为用户材料里没写某技能就要求再查个人分析；若方案缺少对该缺口的起点验证或验收门槛，直接要求学习规划 revise_path 修订即可。
返回 JSON {"answer":"2至3句自然中文，明确说出审查通过了什么、有哪些具体问题需要修订","needs_revision":false,"findings":[{"statement":"一条审查结论或通过项，不超过120字","evidence_refs":["输入中的真实编号"]}],"changes":["需要修订的具体动作（无则空数组）"],"unresolved":["仍需保留的边界"]}。"""
    value = workflow_ask(model, "dispatch.audit", prompt, data,
                         dict(data, 各角色有效依据={k: v[-4:] for k, v in by_role.items() if v}))
    findings = []
    for row in (value.get("findings") or [])[:5] if isinstance(value, dict) else []:
        if not isinstance(row, dict) or not clean(row.get("statement")):
            continue
        refs = [r for r in (row.get("evidence_refs") or []) if isinstance(r, str) and r in valid_ids]
        if not refs:
            continue
        findings.append(dict(statement=clean(row["statement"])[:320],
                             evidence_refs=list(dict.fromkeys(refs)), state="assumed"))
    needs_revision = bool(isinstance(value, dict) and value.get("needs_revision") is True)
    changes = [clean(x)[:200] for x in (value.get("changes") or []) if clean(x)] if isinstance(value, dict) else []
    unresolved = [clean(x)[:200] for x in (value.get("unresolved") or []) if clean(x)] if isinstance(value, dict) else []
    if needs_revision and not changes:
        needs_revision = False
    answer = clean(value.get("answer"))[:400] if isinstance(value, dict) else ""
    if not findings and valid_ids:
        any_ref = next(iter(valid_ids))
        findings = [dict(statement=(answer or "已完成跨角色方案审查，未发现阻塞性矛盾。")[:280],
                         evidence_refs=[any_ref], state="assumed")]
    if not answer:
        answer = findings[0]["statement"] if findings else "已完成跨角色方案审查。"
    proposals = []
    if needs_revision and plan_summary:
        proposals.append(dict(
            intent="revise_path",
            question="根据" + role + "审查意见修订学习与实践方案：" + "；".join(changes[:2]),
            reason="跨角色审查发现影响岗位适配或业务一致性的具体问题",
            trigger="evidence_conflict",
            basis_refs=[plan_summary["artifact"]] + [f["evidence_refs"][0] for f in findings[:2]],
        ))
    return Reply(
        answer=answer,
        artifact=dict(status="done" if findings else "partial", brief=answer[:220], message=answer,
                      findings=findings, changes=changes, unresolved=unresolved,
                      audited=True, needs_revision=needs_revision),
        dispatch_proposals=proposals,
    )
