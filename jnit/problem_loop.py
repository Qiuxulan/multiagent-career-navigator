"""Review unanswered user questions, business closure, peer reconciliation and cross-audits."""
import re
from .advisors import instructions
from .agents import Reply
from .capabilities import live
from .context_budget import workflow_ask
from .coordinator import Coordinator
from .deliverables import clean
from .dispatch_rules import SCENARIOS
from .goal_loop import current
from .proof import P, J, I, L
from .publication import FINAL, is_final_artifact

MAX_FRONTIER_EXPANSIONS = 8
MAX_POST_CLOSURE_EXPANSIONS = 1
FINAL_ONLY = ("finalize_recommendation", "feedback_impact")


def is_narrow_goal(goal):
    """Distinguish explicit single-domain / narrow queries from comprehensive career + planning goals."""
    text = str(goal or "")
    if re.search(
        r"只(?:回答|问|看|分析|检查|核查)(?:行业|岗位|个人|学习)"
        r"|不需要.{0,12}(?:个人画像|岗位|学习计划|完整课程表)"
        r"|无需.{0,12}(?:完整课程表|学习计划|岗位|行业)"
        r"|仅比较|只比较.{0,14}(?:职责|先修|成本)",
        text,
    ):
        return True
    asks_career = bool(re.search(r"岗位|职位|实习|投递|主线|主备|主投|方向|职业|求职|招聘|比较|对比", text))
    asks_plan = bool(re.search(r"学习|路径|路线|计划|规划|作品|练习|阶段|复盘|备考|准备|验收|周|小时", text))
    return not (asks_career and asks_plan)


def _live_refs(c, artifacts):
    refs = [a["id"] for a in artifacts if a.get("id") in c.refs
            and any(live(c.graph, f["id"]) for f in a.get("findings", []))]
    return refs[-8:] or [a["id"] for a in artifacts if a.get("id") in c.refs][-4:] or ["USER_GOAL"]


def closure_gaps(c):
    """Return unmet genuine business-closure items for comprehensive planning goals (no fake min_turns)."""
    if is_narrow_goal(c.goal) or c.scoped_only:
        return []
    arts = [a for a in c.artifacts if not is_final_artifact(a) and not a.get("branch")]
    if not arts:
        return []
    pos = {a["id"]: idx for idx, a in enumerate(arts)}
    done_keys = {t.get("closure_key") for t in c.tasks.values()
                 if t.get("closure_key") and t["status"] in ("done", "resolved", "partial", "failed", "blocked")}
    j_arts = [a for a in arts if a["role"] == J and not a["intent"].startswith("audit_") and a["intent"] != "feedback_respond"]
    i_arts = [a for a in arts if a["role"] == I and not a["intent"].startswith("audit_") and a["intent"] != "feedback_respond"]
    l_cost_arts = [a for a in arts if a["role"] == L and a["intent"] in ("compare_paths", "check_prerequisites", "draft_path", "revise_path", "feedback_redesign", "feedback_reschedule")]
    l_plan_arts = [a for a in arts if a["role"] == L and a.get("learning", {}).get("routes")
                   and a["intent"] in ("draft_path", "revise_path", "finalize_plan", "feedback_reschedule", "feedback_redesign")]
    j_reconciles = [a for a in j_arts if a["intent"] == "revise_candidates" or a.get("reconciled")]
    all_audits = [a for a in arts if a["intent"] in ("audit_fit", "audit_recommendation", "audit_plan") or a.get("audited")]
    cross_audits = [a for a in all_audits if a["intent"] in ("audit_fit", "audit_recommendation") or a["role"] != L]

    offline = bool(re.search(r"不联网|不要联网|无需联网|禁止联网", str(c.goal or "")))
    asks_industry = (not offline and (
        bool(re.search(r"行业|业务|案例|场景|市场|前景|趋势|商业|落地|企业|长期发展", str(c.goal or "")))
        or any(re.search(r"行业|业务落地|前景|趋势|景气|缩招|饱和", str(u))
               for a in arts for u in a.get("unresolved", []))
    ))
    unmet = []
    # 1. Career <-> Industry cross-source verification and callback reconciliation.
    if not j_arts and "career_base" not in done_keys:
        unmet.append(dict(
            key="career_base",
            label="缺少候选方向的真实岗位职责与门槛核查",
            task=dict(intent="compare_roles",
                      question="核查目标候选方向的真实岗位职责、必备与加分要求及能力差距。",
                      reason="综合职业定位需要可核验的岗位原文作为比较基线",
                      trigger="blocking_gap", basis_refs=_live_refs(c, arts)),
        ))
    if asks_industry and not i_arts and "industry_verify" not in done_keys:
        unmet.append(dict(
            key="industry_verify",
            label="岗位与方向前提尚未经过行业业务落地与风险反证核验",
            task=dict(intent="verify_premise",
                      question="核查候选方向在真实企业中的业务落地场景、适用边界与潜在风险或反例，说明对方向选择的影响。",
                      reason="需要跨源核验行业前提与风险，避免仅凭岗位片段下结论",
                      trigger="blocking_gap", basis_refs=_live_refs(c, j_arts or arts)),
        ))
    if j_arts and i_arts and not l_plan_arts:
        latest_i = i_arts[-1]
        latest_j = j_arts[-1]
        reconciled_after_i = any(pos[a["id"]] > pos[latest_i["id"]] for a in j_reconciles)
        if pos[latest_i["id"]] > pos[latest_j["id"]] and not reconciled_after_i and "reconcile_industry" not in done_keys:
            unmet.append(dict(
                key="reconcile_industry",
                label="行业核验与风险反证结果尚未回传职业匹配修订候选评估",
                task=dict(intent="revise_candidates",
                          question="结合行业分析返回的业务落地与风险反证，核对并修订原候选方向排序与适用边界。",
                          reason="行业风险或场景边界会改变候选方向的优先级与投递条件",
                          trigger="new_finding", basis_refs=_live_refs(c, [latest_j, latest_i]),
                          request_artifact=latest_j["id"], closure_reconcile=True),
            ))

    # 2. Learning cost / burden assessment before locking final direction & concrete plan.
    if j_arts and not l_cost_arts and "learning_cost" not in done_keys:
        unmet.append(dict(
            key="learning_cost",
            label="锁定方向排序前，学习规划尚未评估各候选路线的先修、准备成本与长期负担",
            task=dict(intent="compare_paths",
                      question="结合已有个人基础、岗位差距与行业场景，提前比较各候选方向的共享先修、阶段准备成本与长期学习负担，指出可能影响方向选择的瓶颈。",
                      reason="准备成本与可行性可能改变主备方向排序",
                      trigger="blocking_gap", basis_refs=_live_refs(c, arts)),
        ))
    if j_arts and l_cost_arts and not l_plan_arts:
        latest_l = l_cost_arts[-1]
        reconciled_after_l = any(pos[a["id"]] > pos[latest_l["id"]] for a in j_reconciles)
        if not reconciled_after_l and "reconcile_cost" not in done_keys:
            unmet.append(dict(
                key="reconcile_cost",
                label="学习规划的准备成本与可行性评估尚未纳入职业匹配的主备方向排序",
                task=dict(intent="revise_candidates",
                          question="结合学习规划给出的准备成本、先修瓶颈与个人/行业证据，确认或修订主备方向排序与改选条件。",
                          reason="将学习投入可行性真正纳入方向取舍后再定具体排期",
                          trigger="new_finding", basis_refs=_live_refs(c, [j_arts[-1], latest_l] + i_arts[-1:]),
                          request_artifact=j_arts[-1]["id"], closure_reconcile=True),
            ))
        elif "draft_plan" not in done_keys:
            unmet.append(dict(
                key="draft_plan",
                label="主备方向已结合成本确定，但尚未产出带阶段任务、实践作品与验收标准的详细学习方案",
                task=dict(intent="draft_path",
                          question="按结合成本与风险确定的主备方向，制定带阶段任务、时间预算、学习资源、实践作品与验收标准的执行方案。",
                          reason="用户要求可执行的学习与实践准备路径",
                          trigger="blocking_gap", basis_refs=_live_refs(c, arts)),
            ))

    # 3. Cross-role audit of drafted learning/practice plan + revision if substantive flaws found.
    if l_plan_arts:
        draft_plans = [a for a in l_plan_arts if a["intent"] in ("draft_path", "feedback_redesign")]
        audit_anchor = draft_plans[-1] if draft_plans else l_plan_arts[0]
        anchor_pos = pos[audit_anchor["id"]]
        post_cross = [a for a in cross_audits if pos[a["id"]] > anchor_pos]
        post_any = [a for a in all_audits if pos[a["id"]] > anchor_pos]
        if not post_cross:
            if j_arts and "audit_fit" not in done_keys:
                unmet.append(dict(
                    key="audit_fit",
                    label="已生成学习与实践方案，尚未经过职业匹配交叉核查是否覆盖 JD 硬门槛与能力边界",
                    task=dict(intent="audit_fit",
                              question="对照已核验的岗位原文和个人证据，审查当前学习与实践方案是否覆盖关键硬门槛、有无夸大个人基础或遗漏核心差距，提出具体修改意见。",
                              reason="跨角色审查可发现方案与真实岗位要求脱节或过度承诺的问题",
                              trigger="draft_review", basis_refs=_live_refs(c, [l_plan_arts[-1]] + j_arts[-1:])),
                ))
            elif i_arts and "audit_recommendation" not in done_keys:
                unmet.append(dict(
                    key="audit_recommendation",
                    label="已生成学习与实践方案，尚未经过行业分析核查练习场景与业务适用边界",
                    task=dict(intent="audit_recommendation",
                              question="对照真实业务案例，审查当前方向理由与实践项目场景是否合理、有无夸大行业趋势，指出应调整之处。",
                              reason="跨角色审查可防止实践方案脱离真实业务场景",
                              trigger="draft_review", basis_refs=_live_refs(c, [l_plan_arts[-1]] + i_arts[-1:])),
                ))
        needs_fix = [a for a in post_any if a.get("needs_revision")]
        if needs_fix:
            revised_after_audit = any(
                a["intent"] in ("revise_path", "feedback_redesign", "feedback_reschedule")
                and pos[a["id"]] > pos[needs_fix[-1]["id"]]
                for a in arts
            )
            if not revised_after_audit and "revise_after_audit" not in done_keys:
                unmet.append(dict(
                    key="revise_after_audit",
                    label="跨角色审查指出了方案需要修改的具体问题，学习规划尚未据此修订",
                    task=dict(intent="revise_path",
                              question="根据跨角色审查意见修订受影响的任务目标、验收标准或风险应对，保留合理部分。",
                              reason="审查发现实质问题后必须修订方案再交付",
                              trigger="evidence_conflict", basis_refs=_live_refs(c, [l_plan_arts[-1], needs_fix[-1]])),
                ))
    return unmet


def _queue_synthesis(c, reason):
    refs = [a["id"] for a in c.artifacts if not is_final_artifact(a)
            and any(live(c.graph, f["id"]) for f in a.get("findings", []))]
    task = Coordinator.add(c, dict(intent="finalize_recommendation", question=c.goal,
        reason=reason or "关键问题已处理，汇总已有证据与边界", trigger="finalization",
        basis_refs=refs[-10:] or ["USER_GOAL"]), "问题完成核查")
    if task:
        task["problem_driven"] = True
    return task


def _add_closure_task(c, item):
    spec = dict(item["task"])
    extras = {k: spec.pop(k) for k in ("request_artifact", "closure_reconcile") if k in spec}
    task = Coordinator.add(c, spec, "业务闭环核查")
    if task:
        task["closure_key"] = item["key"]
        task.update(extras)
    return task


def review_goal(c, model):
    _, final = current(c)
    if not c.artifacts:
        return
    if final and not c.dirty:
        c.goal_review = dict(ready=True, reason="沿用尚未受新信息影响的有效结论", gaps=[])
        return
    if c.graph.pending() or any(t["status"] in ("running", "pending", "retry_wait", "failed", "blocked")
                                for t in c.tasks.values()):
        return
    signature = tuple((a["id"], a.get("status")) for a in c.artifacts)
    if signature == getattr(c, "review_signature", None):
        return
    c.review_signature = signature
    expansions = getattr(c, "frontier_expansions", 0)
    if expansions >= MAX_FRONTIER_EXPANSIONS:
        c.goal_review = dict(ready=True,
            reason="已达到补充调查次数上限，按现有有效证据与明确边界汇总结论", gaps=[], tasks=[])
        c.goal_reviews = getattr(c, "goal_reviews", []) + [
            dict(c.goal_review, artifacts=[a["id"] for a in c.artifacts])]
        _queue_synthesis(c, c.goal_review["reason"])
        return

    narrow = is_narrow_goal(c.goal)
    unmet_closure = closure_gaps(c)
    post_expansions = getattr(c, "post_closure_expansions", 0)
    post_cap = 2 if narrow else MAX_POST_CLOSURE_EXPANSIONS
    if not unmet_closure and post_expansions >= post_cap:
        c.goal_review = dict(ready=True,
            reason="核心业务闭环与补充核查已完成，按现有有效证据与明确条件汇总结论", gaps=[], tasks=[])
        c.goal_reviews = getattr(c, "goal_reviews", []) + [
            dict(c.goal_review, artifacts=[a["id"] for a in c.artifacts])]
        _queue_synthesis(c, c.goal_review["reason"])
        return

    arts = []
    for a in c.artifacts:
        if is_final_artifact(a) or a.get("branch"):
            continue
        arts.append(dict(id=a["id"], role=a["role"], task=a["intent"],
            findings=[dict(id=f["id"], product=f.get("product"), text=f["statement"], state=f.get("state"))
                      for f in a.get("findings", []) if live(c.graph, f["id"])],
            unresolved=a.get("unresolved", [])[:3]))
    prior_gaps = [g for r in getattr(c, "goal_reviews", [])[-3:] for g in r.get("gaps", [])][:6]
    data = dict(
        goal=c.goal, conditions=c.context, results=arts[-12:],
        completed=[dict(intent=t["intent"], role=t["role"], question=t["question"][:180], status=t["status"])
                   for t in c.tasks.values()][-14:],
        prior_gaps=prior_gaps,
        closure_check=dict(narrow=narrow, unmet=[u["label"] for u in unmet_closure]),
        has_personal_materials=getattr(c, "has_personal_materials", True),
        actions={k: dict(role=v[0], when=v[1]) for k, v in SCENARIOS.items() if k not in FINAL_ONLY},
    )
    prompt = """检查用户真正要求的问题是否已完成实质业务闭环。不要为了凑轮数派单，也不能在关键闭环未完成时草率收尾。
判断规则：
1. 若 closure_check.narrow 为 true（用户只问单一领域或明确不要完整规划）：只核查用户实际要求的部分，不扩展无关角色。
2. 若 closure_check.narrow 为 false（综合求职方向比较 + 学习路径规划）：必须确认以下闭环后才允许 ready=true：
   - 岗位与行业存在跨源前提时，已做行业核验/风险反证并回传修订候选评估；
   - 锁定方向排序前，已由学习规划评估准备成本/长期负担并纳入取舍；
   - 已产出学习/实践方案时，至少经过一轮跨角色审查（audit_fit 或 audit_recommendation），若有实质修改意见则由 revise_path 修订。
3. 严禁因为岗位中出现但用户材料从未提及的技能、缺失材料或次要细节向个人分析派发 verify_skill；未展示的能力直接作为待验证缺口交由学习规划诊断。仅在已有材料确有相关项目且关键细节会改变排序时才可核查。
4. 当 closure_check.unmet 为空数组时，说明核心业务闭环已全部完成：若剩余问题只是用户未提供的客观条件（如学历/届别/城市）、某方向经搜索后仍缺公开样本、或学习方案已明示超支/顺延边界（不要反复要求 revise_path 重复压缩同一组任务工时），请直接返回 ready=true 并将这些边界写入汇总条件，避免无止境追查。
5. 已经查过而无新增依据的问题不要改写后重查。普通未知可明确保留。
返回 JSON {"ready":true,"reason":"为何可以汇总或仍缺哪个闭环","gaps":["尚未闭环的关键问题"],"tasks":[{"intent":"允许动作","question":"具体问题","reason":"会改变哪个决定","trigger":"blocking_gap","basis_refs":["USER_GOAL或结果中的真实编号"]}]}。
最多两项任务。intent 必须严格使用 actions 中的英文键名。没有关键缺口则 ready 为 true、tasks 为空。"""
    try:
        value = workflow_ask(model, "dispatch.frontier", prompt, data, data)
        if not isinstance(value, dict):
            raise ValueError("完成核查格式错误")
    except (ValueError, RuntimeError, AttributeError, TypeError, KeyError) as exc:
        c.goal_review = dict(ready=False, gaps=["本轮目标完成核查未成功，保留已有成果"], error=type(exc).__name__)
        c.goal_reviews = getattr(c, "goal_reviews", []) + [dict(c.goal_review, artifacts=list(signature))]
        return

    added = []
    proposed_tasks = value.get("tasks", [])[:2] if isinstance(value.get("tasks"), list) else []
    for proposal in proposed_tasks:
        if not isinstance(proposal, dict) or proposal.get("intent") in FINAL_ONLY:
            continue
        proposal = dict(proposal)
        proposal.setdefault("trigger", "blocking_gap")
        # Route through Collaboration.add so personal verify_skill guardrails also apply to frontier tasks.
        task = c.add(proposal, "问题缺口")
        if task:
            added.append(task["id"])

    # For comprehensive planning goals, enforce genuine unmet business-closure steps
    # if the model prematurely returned ready=True with no tasks.
    if not added and unmet_closure:
        fallback_task = _add_closure_task(c, unmet_closure[0])
        if fallback_task:
            added.append(fallback_task["id"])

    if added:
        c.frontier_expansions = expansions + 1
        if not unmet_closure:
            c.post_closure_expansions = post_expansions + 1
    gaps = [str(x)[:240] for x in value.get("gaps", [])[:4]] if isinstance(value.get("gaps"), list) else []
    if not gaps and added and unmet_closure:
        gaps = [u["label"] for u in unmet_closure[:2]]
    ready = not added and ((value.get("ready") is True and not proposed_tasks) or bool(proposed_tasks))
    reason = str(value.get("reason", ""))[:400]
    if not added and proposed_tasks:
        reason = (reason + "；待补任务与已有工作重复或受核查边界限制，按现有证据与边界汇总。").strip("；")
    c.goal_review = dict(ready=ready, reason=reason, gaps=[] if ready else gaps,
                         caveats=gaps if ready and proposed_tasks else [], tasks=added)
    c.goal_reviews = getattr(c, "goal_reviews", []) + [dict(c.goal_review, artifacts=[a["id"] for a in c.artifacts])]
    if c.goal_review["ready"]:
        _queue_synthesis(c, c.goal_review["reason"])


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
不要因为用户材料未提及的技能细节向个人分析派发 verify_skill。仅在确实需要下游采取明确行动（如按新排序生成详细排期 draft_path 或核查新行业前提）时，才在 dispatch_proposals 提出至多一项后续任务（intent 严格使用 允许的后续动作 英文键名），否则填空数组。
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
