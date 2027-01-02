"""Convert authorized feedback into evidence-linked work in the existing queue."""

from copy import deepcopy
import re

from .advisors import instructions
from .agents import Reply, invoke
from .context_budget import workflow_ask
from .dialog import short_id
from .routing import trial
from .learning import budget, latest, snapshot, learning, reprice
from .team import review
from .report_versions import time_fact

P, J, I, L = "个人分析", "职业匹配", "行业分析", "学习规划"


def seed(c, prior):
    """Import completed evidence, never inherit pending work or previous billing."""
    c.scoped = True
    for t in prior:
        a = deepcopy(t.get("artifact") or {})
        if not a.get("id") or not a.get("task_id"):
            continue
        c.artifacts.append(a)
        for ref in [a["id"]] + [
            v.get("id")
            for v in a.get("findings", []) + a.get("sources", [])
            if v.get("state") != "superseded"
        ]:
            if ref:
                c.refs.add(ref)
                c.ref_owner[ref] = a["role"]
        for f in a["findings"]:
            if f.get("state") != "superseded":
                c.refs.update(f["evidence_refs"])


def targets(kind, owner, has_plan):
    if kind in ("exclude","remove_direction","restore","mute","clarify_scope","preference"):
        return [(owner,"boundary")]+([(J,"impact")] if has_plan and kind not in ("mute","clarify_scope") else [])
    if kind == "question":
        return [(owner, "respond")]
    if kind == "time":
        return [(L, "reschedule"), (J, "impact")] if has_plan else [(L, "confirm")]
    if kind == "eligibility":
        return [(J, "verify_job_evidence"), (J, "impact")]
    if kind in ("ownership", "repository"):
        return [(P, "revise_profile"), (J, "impact")] + (
            [(L, "reschedule")] if has_plan else []
        )
    if kind == "direction":
        return [
            (J, "compare_roles"),
            (I, "compare_industries"),
            (J, "impact"),
            (L, "redesign"),
        ]
    if kind == "industry":
        return [(I, "verify_premise"), (J, "impact")]
    if kind == "lookup":
        action = {
            J: "verify_job_evidence",
            I: "verify_premise",
            P: "verify_skill",
            L: "redesign",
        }[owner]
        return [(owner, action)] + ([(J, "impact")] if owner != L else [])
    return [(L, "redesign")]


def invalidate(c, ev):
    # Retain old findings for inspection, with an explicit retirement state.
    ev["retired"] = []
    for a in c.artifacts:
        for f in a.get("findings", []):
            if f["state"] == "superseded":
                continue
            from .cooperation import time_dependent
            budget_link=time_dependent(a,f) if getattr(c,"cooperative",False) else a["role"] != P and time_fact(f)
            replaced_choice=(bool(ev.get("selected_route")) and
                            (a.get("problem_driven") or (a.get("learning") and f.get("product") in ("L03","L06","L08"))))
            if replaced_choice or ("time" in ev.get("intents", [ev["kind"]]) and not ev.get("same_budget") and budget_link):
                f.update(state="superseded", replaced_by=ev["id"])
                ev["retired"].append(f["id"])
                c.refs.discard(f["id"])


def enqueue(c, box, events):
    if not events:return
    from .routing import resolve
    routes={}
    if getattr(c,"cooperative",False):
        with box.lock:
            prior=[e["kind"] for e in box.receipts if e not in events]
        for ev in events:
            routes[ev["id"]]=resolve(getattr(c,"router",None),ev,c.goal,prior)
            prior.append(routes[ev["id"]]["kind"])
    with box.lock:
        for ev in events:
            route=routes.get(ev["id"])
            if route:
                ev.update(kind=route["kind"],owner=route["owner"],intents=route["intents"],routing=route)
                if route.get("subject"):ev["subject"]=route["subject"]
                if "budget_text" in route:ev["budget_text"]=route["budget_text"]
                if route["kind"]=="eligibility":
                    c.context["用户确认的岗位条件"]=ev["text"]
            time_text=ev.get("budget_text",ev["text"])
            last = next(
                (
                    a["learning"]
                    for a in reversed(c.artifacts)
                    if a.get("learning", {}).get("routes") and not a.get("branch")
                ),
                None,
            )
            from .choices import resolve_change
            choice=resolve_change(c,ev,last,route,box.receipts[:box.receipts.index(ev)])
            selected_route=choice.get("index")
            if (selected_route is not None or choice.get("career")) and not route.get("simulation"):
                # Preserve a concrete time change even if the router returned a single intent.
                if "time" not in ev["intents"] and budget(time_text)["confirmed"] and not re.search("不变|照旧|按原|假设|如果|要是",ev["text"]):
                    ev["intents"].append("time")
            if choice.get("ask"):
                c.__dict__.setdefault("clarifications_due",{})["time" if ev.get("uncertain_time") else "direction"]=choice["ask"]
                owner=ev.get("target") or (L if ev.get("uncertain_time") else J)
                ev.update(kind="question",owner=owner,intents=["question"],clarification=choice["ask"])
                route.update(kind="question",owner=owner,intents=["question"],secondary="",mode="guarded",
                             override="候选或时间口径不唯一，确认前保留原记录")
            if choice.get("career") or selected_route is not None:
                getattr(c,"clarifications_due",{}).pop("direction",None)
                c.context.pop("用户指定职业目标",None)
            if choice.get("career"):
                focus=choice["career"]
                ev.update(kind="direction",owner=J,intents=["direction"]+[v for v in ev["intents"] if v=="time"])
                route.update(kind="direction",owner=J,intents=ev["intents"],focus=focus,secondary="",
                             override="用户明确选择职业目标，沿用个人证据和有效预算")
                ev["career_choice"]=focus
                c.context["用户指定职业目标"]=focus
            if choice and not ev.get("uncertain_time"):
                # A new choice supersedes any restored retry of the old unanswered choice.
                for previous in box.receipts:
                    if previous is ev:break
                    if previous.get("clarification") and bool(previous.get("uncertain_time"))==bool(ev.get("uncertain_time")):
                        previous.update(status="已被更新替代",retired_by=ev["id"])
                    elif previous.get("routing",{}).get("model_candidate",{}).get("kind")!="direction":continue
                    for pending in c.tasks.values():
                        if pending.get("event")==previous["id"] and pending.get("answer_repair") and pending["status"]=="pending":
                            pending["status"]="replaced"
                            previous.update(status="已被更新替代",retired_by=ev["id"])
            if selected_route is not None:
                name=last["routes"][selected_route]
                name=name.get("original_name") or name["name"]
                c.context["用户已选方向"]=name
                ev["selected_route"]=name
                ev.update(kind="direction",owner=L,intents=["direction"]+[v for v in ev.get("intents",[]) if v=="time"])
                if route:
                    route.update(kind="direction",owner=L,focus=name,intents=ev["intents"],secondary="",
                                 mode="guarded",override="本次选择唯一匹配现有路线，保留原预算和已验证的工作")
            elif ev["kind"]=="direction":
                c.context.pop("用户已选方向",None)
            kind, owner = ev["kind"], ev["owner"]
            plan = targets(kind, owner, bool(last))
            if getattr(c, "policy", None) == "quality":
                from .goal_loop import feedback_plan

                plan = feedback_plan(c, ev, last)
            if (
                getattr(c, "policy", None) in ("evidence", "quality")
                and kind == "time"
                and last
            ):
                # The first ranking will already see the new schedule.
                decisions = [
                    a
                    for a in c.artifacts
                    if a["role"] == J
                    and a["intent"]
                    in (
                        "revise_candidates",
                        "finalize_recommendation",
                        "feedback_impact",
                    )
                ]
                if not decisions:
                    plan = [(L, "reschedule")]
            if getattr(c,"cooperative",False):
                from .publication import FINAL
                from .discourse import extra_plan
                plan=extra_plan(ev) or plan
                if kind=="eligibility" and ev.get("key") and route and route.get("model_candidate",{}).get("kind") in ("eligibility","question"):
                    # A reply is evidence. Only order fresh research for an identified gap.
                    plan=[(J,"respond")]
                if ev.get("clarification"):
                    plan=[(owner,"respond")]
                elif ev.get("career_choice"):
                    # Reuse the comparison. Let proposals and the goal review decide what is missing.
                    plan=[(J,"impact")] if any(a["role"]==J for a in c.artifacts) else [(J,"compare_roles")]
                if selected_route is not None:
                    # A choice among previously costed routes only requires a scope update.
                    # Further investigation is requested via normal proposals or the goal review.
                    plan=[(L,"reschedule")]
                if kind in ("discussion","eligibility") and "time" in ev.get("intents",[]) and last:
                    if budget(time_text, last["budget"]) != last["budget"]:
                        plan.insert(0,(L,"reschedule"))
                    else:
                        ev["intents"].remove("time")
                if not ev.get("career_choice") and not any(a["intent"] in FINAL for a in c.artifacts):
                    plan=[p for p in plan if p[1]!="impact"] or [(owner,"respond")]
                if kind=="question" and ev.get("target"):
                    plan=[(ev["target"],"respond")]
            if ev.get("key") and kind=="ownership" and ev.get("target") and ev["target"]!=P:
                # First update the evidence. Return to the asker with the new facts.
                op={J:"check_requirements",I:"verify_premise",L:"redesign"}[ev["target"]]
                if not any(r==ev["target"] and action!="impact" for r,action in plan):
                    plan.insert(1,(ev["target"],op))
            elif ev["target"] and plan[0][0] != ev["target"] and kind!="explore" and not (choice and ev.get("key")):
                plan.insert(0, (ev["target"], "respond"))
            if route and route.get("secondary") and not any(r==route["secondary"] for r,_ in plan):
                plan.append((route["secondary"],"respond"))
            if route and kind in ("question","preference","horizon") and not route.get("simulation") and re.search(
                    "我.{0,8}(?:偏好|更喜欢|更倾向|不太想|更希望|不感兴趣)",ev["text"]):
                c.context["用户表达的职业偏好"]=ev["text"]
                ev["preference_recorded"]=True
            if "time" in ev.get("intents",[kind]) and not (route or {}).get("simulation") and "weekly" in budget(time_text)["confirmed"]:
                getattr(c,"clarifications_due",{}).pop("time",None)
                for prior in box.receipts:
                    if prior.get("uncertain_time") and prior.get("status")=="待确认":prior.update(status="已被更新替代",retired_by=ev["id"])
            if "time" in ev.get("intents", [kind]) and not last and not (route or {}).get("simulation"):
                from .decision_state import apply_budget
                base=budget(c.goal)
                if c.context.get("effective_budget"):
                    base.update(c.context["effective_budget"],confirmed=c.context.get("budget_confirmed",base["confirmed"]))
                b=budget(time_text,base)
                if b["confirmed"]:
                    apply_budget(c,b,ev["id"])
                    ev["new_budget"]=b
            if "time" in ev.get("intents", [kind]) and last:
                ev["old_budget"] = last["budget"]
                if kind != "explore" and not (route or {}).get("simulation") and (ev.get("career_choice") or any(op=="reschedule" for _,op in plan)):
                    from .decision_state import apply_budget
                    base=dict(last["budget"])
                    base.update(c.context.get("effective_budget",{}),confirmed=c.context.get("budget_confirmed",base.get("confirmed",[])))
                    ev["new_budget"]=budget(time_text,base)
                    apply_budget(c,ev["new_budget"],ev["id"])
            if kind == "time":
                for old in c.tasks.values():
                    if old.get("kind") == "time" and old["status"] in (
                        "pending",
                        "retry_wait",
                    ):
                        old["status"] = "replaced"
                        for x in box.receipts:
                            if x["id"] == old["event"]:
                                x["status"] = "已被更新替代"
            ev["before"] = [t["intent"] for t in c.eligible() if not t.get("event")][:5]
            ev["preserved"] = [
                r
                for r in (P, J, I, L)
                if r not in {p[0] for p in plan}
                and any(a["role"] == r for a in c.artifacts)
            ]
            ev["status"] = "已排入复核"
            ev["planned"] = [r for r, _ in plan]
            if route:route["tasks"]=[dict(role=r,action=op) for r,op in plan]
            c.refs.add(ev["id"])
            c.ref_owner[ev["id"]] = "用户"
            invalidate(c, ev)
            from .revisions import prepare,effective
            prepare(c,ev)
            # Source aliases become known only after traversing the evidence graph.
            if ev.get("project_aliases"):
                from .revisions import suppress
                for q in box.items.values():
                    if q["status"]=="open" and suppress([ev],q["question"]):
                        q.update(status="skipped",closed_by=ev["id"])
            c.active_scopes=effective(box.receipts)
            if getattr(c, "graph", None):
                c.graph.nodes[ev["id"]] = dict(
                    id=ev["id"],
                    kind="constraint",
                    statement=ev["text"],
                    scope=ev.get("topic"),intent=kind,
                    state="given",
                    role="用户",
                    refs=[],
                )
                for ref in ev["retired"]:
                    c.graph.retire(c, ref, ev["id"])
            after = []
            for role, op in plan:
                ident = "D" + short_id()
                returning=bool(ev.get("key") and kind=="ownership" and role!=P and op!="impact")
                question=ev["text"]
                if returning:
                    question="原问题："+ev["reply_to"]+"\n用户补充："+ev["text"]+"\n结合更新后的个人经历修订受影响的判断，说明变化，勿重复询问已回答内容。"
                task = dict(
                    id=ident,
                    role=role,
                    intent="feedback_" + op,
                    question=question,reply_to=ev.get("reply_to",""),reply_key=ev.get("key"),returning=returning,
                    reason=(
                        "用户在群内点名，优先回答。"
                        if ev["target"] == role
                        else "用户补充信息，核对受影响的判断。"
                    ),
                    trigger="user_question"
                    if kind == "question"
                    else "condition_changed",
                    basis_refs=[ev["id"]],
                    depends_on=([] if getattr(c,"cooperative",False) and kind=="direction" and op=="compare_industries" else
                                [v["id"] for v in c.tasks.values() if v.get("event")==ev["id"] and v.get("op") in ("compare_roles","compare_industries")]
                                if getattr(c,"cooperative",False) and op=="redesign" and kind=="direction" else after),
                    priority=-1,
                    status="pending",
                    expected_output="给出处理结果、证据、变化和保留项",
                    origin=ev["source"],
                    event=ev["id"],addressed=ev["target"]==role,
                    kind=kind,
                    op=op,
                    material_ids=ev.get("material_ids", []),
                    response_scope=(route or {}).get("scope","normal"),
                    topic=ev.get("topic",""),focus=(route or {}).get("focus",""),
                    intents=ev.get("intents", [kind]),
                )
                if ev.get("subject"):task["subject"]=ev["subject"]
                if ev.get("clarification"):task["clarification"]=ev["clarification"]
                if ev.get("career_choice"):
                    task["question"]+=" 用户明确选择的职业目标为「"+ev["career_choice"]+"」。核对可复用成果及需要调整的部分；缺少证据时提出具体补查。"
                if kind=="explore" and op in ("compare_industries","compare_roles"):
                    for probe in (route or {}).get("model_candidate",{}).get("probes",[]):
                        if probe["owner"]==role:
                            task.update(reason=probe["effect"],probe_value=probe)
                if op=="exchange":
                    from .discourse import actor_order
                    task.update(intent="feedback_respond",topic_key=ev["id"],forum_roles=actor_order(kind,ev))
                if selected_route is not None and op=="reschedule":
                    task["align_pick"]=selected_route
                    task["selected_route"]=name
                if op=="history":task["intent"]="feedback_respond"
                if op=="repository":
                    prior_git = next((a for a in reversed(c.artifacts) if a.get("github")),None)
                    if prior_git and not task["material_ids"]:
                        task["prior_paths"] = {x["material_id"]:x["paths"] for x in prior_git["github"]}
                c.tasks[ident] = task
                after = [ident]
            c.context["用户确认的补充"] = box.shared()


def priority_task(c):
    for t in c.eligible():
        if not t.get("event"):
            continue
        t["status"] = "running"
        refs = list(dict.fromkeys(a["id"] for a in reversed(c.artifacts)))[:8]
        t["basis_refs"] = list(dict.fromkeys(t["basis_refs"] + refs))
        c.decisions.append(
            dict(
                candidates=[t["id"]] + [v["id"] for v in c.eligible()],
                selected=t["id"],
                role=t["role"],
                question=t["question"],
                basis_refs=t["basis_refs"],
                trigger=t["trigger"],
                method="user_feedback",
                priority=-1,
                reason=t["reason"],
            )
        )
        return t
    return None


def public_answer(text,role,refs,facts):
    """Preserve the relevant part of a public answer when another sentence overclaims ownership."""
    from .capabilities import upgrade
    if not refs or not upgrade(text):
        return text
    sentences=re.split(r"(?<=[。！？])",text)
    kept="".join(s for s in sentences if not upgrade(s)).strip()
    if kept and not re.match("因此|据此|由此|所以",kept):
        return kept
    return next((claim for key,claim,state in facts if key in refs and state=="supported" and not upgrade(claim)),text)


def declaration_only(t):
    # A statement about division of labour doesn't by itself request a new corpus search.
    text=t.get("question","")
    return (t.get("cooperative") and t.get("op")=="revise_profile" and t.get("kind")=="ownership"
            and not t.get("material_ids") and not t.get("reply_key") and len(text)<=200
            and re.search(r"(?:我|本人|用户)(?:自己|主要|只|当时|实际|是|在.{1,22}中)?(?:负责|参与|完成|实现|写的|做的)",text)
            and not re.search(r"疑问|不确定|核查|检查|核实|查一|找出|追溯|核对|补查|搜|检索代码|查看|深读|证明|新材料|附件|提交记录|[?？]|github|https?://",text,re.I))


def execute(model, t, h, personal):
    op, target, text = t["op"], t["role"], t["question"]
    d = dict(t, user_goal=h["用户目标"],planning_context=h.get("协作状态",{}).get("planning_context",{}))
    old = next((a["learning"] for a in reversed(h.get("协作状态",{}).get("artifacts",[]))
                if a.get("learning",{}).get("routes") and not a.get("branch")),None) or latest(h)
    if t.get("selected_route") and old and op=="reschedule":
        from .plan_ledger import direction
        matches=[i for i,r in enumerate(old["routes"]) if direction(r)==t["selected_route"]]
        if len(matches)!=1:raise ValueError("待调整方向不再唯一对应当前方案")
        d["align_pick"]=matches[0]
        memo=f"{old['budget']['weeks']}周，每周{old['budget']['weekly']:g}小时"
        h=dict(h,用户目标=text,补充条件=h.get("补充条件","")+"\n"+memo if "time" not in t.get("intents",[]) else h.get("补充条件",""))
        d.update(user_goal=text,question=text)
        text+=" 按用户选定的方向复用已有项目、能力和共同任务，说明哪些可用、哪些要替换。如果原范围超出预算，优先裁剪而非回到旧方向。"
    elif t.get("cooperative") and t.get("kind") in ("direction","explore") and op!="impact":
        if t.get("kind")=="explore" and target in (I,J):
            if t.get("focus"):text+=" 只调查本次新增的备选方向："+t["focus"]+"。"
            if t.get("probe_value"):text+=" 重点核对："+t["probe_value"]["source"]+"。"
            text+=" 只用新增方向的检索词。"
            text+="查与问题相关的真实岗位和门槛。" if target==J else "核查实际业务应用和行业依据。"
        # Keep personal evidence and the actual time, without importing past route names.
        state=h["协作状态"]
        fresh=[a for a in state["artifacts"] if a["role"]==P or a.get("event")==t["event"]]
        approved=old["budget"] if old else budget(h.get("补充条件",""))
        memo=f"{approved['weeks']}周，每周{approved['weekly']:g}小时"
        h=dict(h,用户目标=text,补充条件=memo,已有发言=[x for x in h["已有发言"] if x.get("role")==P],
               协作状态=dict(state,artifacts=fresh,constraints=[],capabilities={},coverage={}))
        d["user_goal"]=text
        if op=="redesign":
            text+=" 只围绕当前新方向设计实践项目，按需要区分该方向的不同实践路线。"
    if t.get("clarification"):
        line=t["clarification"]
        reply=Reply(answer=line,artifact=dict(status="done",brief=line,verdict="待确认",
            clarify=dict(question=line,reason="需要明确本次选择或预算口径"),
            findings=[dict(statement=line,evidence_refs=[t["event"]],state="assumed",boundary=True)]))
    elif op=="history":
        from .discourse import retrospective
        reply=retrospective(h)
    elif op=="boundary":
        from .revisions import policy_reply
        reply=policy_reply(t)
    elif op=="apply_scope":
        from .revisions import update_plan
        revised=update_plan(old,h["协作状态"].get("constraints",[]))
        if not revised:
            d.update(intent="new_plan")
        else:
            d.update(intent="apply_scope",scope_plan=revised)
        reply=learning(model,text,h,d)
    elif declaration_only(t):
        from .goal_loop import attach_declaration
        reply=Reply(answer="团队指标仍保留在项目层面。",artifact=dict(status="done",findings=[],brief="已更新分工说明。"))
        attach_declaration(reply,t)
    elif op == "repository":
        from .personal.github_history import examine

        reply = examine(personal, t)
    elif op in ("reschedule", "redesign"):
        d["intent"] = "revise_path" if op == "reschedule" else "new_plan"
        reply = learning(model, text, h, d)
    elif op == "impact":
        d.update(
            intent="revise_candidates",
            question="请处理这条新信息，明确现在的主备方向、保留或修改理由与依据。不要复述失效的预算。"
            + text,
        )
        reply = review(model, h, d)
    elif op == "confirm":
        b = d["planning_context"].get("effective_budget") or budget(h["用户目标"] + "\n" + h["补充条件"])
        line = f"收到准备时间约束。按 {b['weeks']} 周、每周 {b['weekly']:g} 小时，可用 {b['available']:g} 小时。未确认的数值只用于试算，后续按此比较方案。"
        reply = Reply(
            answer=line,
            artifact=dict(
                status="done",
                brief=line,
                findings=[
                    dict(statement=line, state="assumed", evidence_refs=[t["event"]])
                ],
            ),
        )
    elif op=="respond" and not t.get("answer_repair") and target==L and old and t.get("cooperative") and t.get("kind")=="question" and trial(text):
        test=reprice(old,budget(text,old["budget"]))
        route=test["routes"][test["pick"]]
        c=route["cost"]
        from .report_versions import cut_line
        parts=cut_line(dict(budget=test["budget"],schedule=c["schedule"],tasks=test["shared"]+route["tasks"])) or {}
        detail="".join(s+"、".join(v["name"] for v in parts.get(k,[]))+"。" for k,s in (("finish","能完成"),("progress","能先做一部分的是"),("defer","推迟")) if parts.get(k))
        line=f"按这个假设一共可用{test['budget']['available']:g}小时。{route['name']}含缓冲需{c['hours']:g}小时，"+(f"还差{c['shortfall']:g}小时。" if c["shortfall"] else "可以排下。")+detail+"原计划保持不变。"
        reply=Reply(answer=line,artifact=dict(status="done",brief=line,verdict="保留原判",
                    findings=[dict(statement=line,evidence_refs=[t["event"]],state="assumed")]))
    elif (op=="respond" and target==L and old and not t.get("answer_repair")
          and re.search("小时|几周|工时|预算|做不完|不能做完|剩下的时间",text)
          and not re.search("方向|改选|职业|复用|调整|重排|换成|为什么|如何|怎么|合理|研究|学习内容",text)):
        from .capabilities import cost_statement
        row=old["routes"][old["pick"]]; cost=row["cost"]
        latest_ledger=next((a for a in reversed(h["协作状态"]["artifacts"]) if a.get("learning",{}).get("routes")),None)
        refs=[f["id"] for f in (latest_ledger or {}).get("findings",[]) if f.get("product")=="L03"]
        if old.get("ledger") and not old.get("comparison_only"):
            from .plan_ledger import budget_line
            verdict="能排下。" if old["ledger"]["feasible"] else "当前任务超出预算，还需要调整。"
            line=verdict+budget_line(old)
            if len(old["routes"])>1:
                line+="以上只计算当前主线，备选方案单独估算。"
        else:
            line=cost_statement(old)+f"当前主线的净任务为{cost['net_minutes']}分钟，另留{cost['buffer_minutes']}分钟缓冲。"
        later=sum(s["slack"]for s in cost["schedule"] if s["week"]>old["budget"]["weeks"])
        if later:line+=f"预算以外还包含{later}分钟缓冲。"
        reply=Reply(answer=line,artifact=dict(status="done",brief=line,verdict="保留原判",
             findings=[dict(statement=line,evidence_refs=refs,state="assumed")]))
    elif op=="respond" and t.get("cooperative") and target==P and not getattr(model,"delivery_enabled",False) and re.search("团队|分工|证明是我|谁做|我做的|个人贡献",text):
        rows=[f for a in reversed(h["协作状态"]["artifacts"]) if a["role"]==P and a["intent"]!="feedback_respond" for f in a["findings"]
              if f["id"] in h["协作状态"]["decision_refs"]]
        individual=[f for f in rows if f.get("provenance") in ("用户自述","材料自述","个人贡献")][:1]
        project=[f for f in rows if f not in individual and f.get("provenance") not in ("参考资料","用户自述","材料自述","个人贡献")][:2]
        if individual and individual[0].get("item_id"):
            individual=[f for f in rows if f.get("item_id") and f.get("provenance")=="用户自述"]
            line="已确认的分工自述为「"+"；".join(f["quote"] for f in individual)+"」。群内未核验原始材料。"
        else:
            line=("关于分工，按用户自述「"+individual[0]["statement"][:90]+"」。" if individual else "目前还缺能把实现具体对应到你的分工说明或提交记录。")
        if project:line+="项目材料能证明的是"+"。".join(f["statement"][:100].rstrip("。") for f in project)+"。"
        line+="面试时把项目结果和自己负责的动作分开讲。"
        refs=[f["id"] for f in individual+project]
        if old and re.search("工时|预算|每周|几周|多少小时|时间安排",text):
            b=old["budget"]
            label="正式预算" if {"weekly","weeks"}<=set(b.get("confirmed",[])) else "当前估算"
            line+=f"{label}为 {b['weeks']} 周，每周 {b['weekly']:g} 小时，共 {b['available']:g} 小时。"
            plan=next((a for a in reversed(h["协作状态"]["artifacts"]) if a.get("learning",{}).get("routes")),{})
            refs.extend(f["id"] for f in plan.get("findings",[]) if f.get("product")=="L03"
                        and f["id"] in h["协作状态"]["decision_refs"])
        reply=Reply(answer=line,artifact=dict(status="done",brief=line,verdict="保留原判",
            findings=[dict(statement=line,state="assumed",evidence_refs=refs)]))
    elif op=="respond" and not t.get("answer_repair") and t.get("cooperative") and target==J and re.search("加分|优先项",text) and re.search("原文|举例|举一条",text):
        items=[]
        for a in reversed(h["协作状态"]["artifacts"]):
            if a["role"]!=J or a.get("council") or a["intent"]=="feedback_respond":continue
            for f in a["findings"]:
                if f["id"] not in h["协作状态"]["decision_refs"] or not f.get("quote"):continue
                title=next((s["title"] for s in a.get("sources",[]) if s.get("id") in f["evidence_refs"] and s.get("title")),"岗位原文")
                items.append((f["id"],title[:24],f["quote"]))
            if a.get("new_direction"):break
        bonus=next(((key,title,s.strip()) for key,title,q in items for s in re.split("[，,。；;]",q)
                    if len(s.strip())>=6 and re.search("优先|加分|更佳",s)),None)
        basic=next((r for r in items if re.search("熟悉|掌握|在读|编程|学历|熟练",r[2]) and not re.search("优先|加分|更佳",r[2])),None)
        def cite(r):return r[1]+"写的是「"+r[2]+"」。"
        line=("基础要求，"+cite(basic) if basic else "还需要一条明确的基础要求原句。")+("加分项，"+cite(bonus) if bonus else "已留存的引文里还没有明确加分项。")
        line+="建议先核对投递门槛，再用项目演示和岗位对应的技术。"
        refs=[r[0] for r in (basic,bonus) if r]
        reply=Reply(answer=line,artifact=dict(status="done",brief=line,verdict="保留原判" if refs else "待核实",findings=[dict(statement=line,state="assumed",evidence_refs=refs)]))
    elif op == "respond":
        facts = [
            (f["id"], f["statement"][:180], f["state"])
            for a in reversed(h["协作状态"]["artifacts"])
            for f in a["findings"]
            if f["state"] != "superseded" and a["role"] == target
            and (not t.get("cooperative") or (a["intent"]!="feedback_respond" and f["id"] in h["协作状态"].get("decision_refs",())))
        ][:16]
        if t.get("cooperative") and (target in (J,L) or t.get("answer_repair") or t.get("response_scope")=="explain"):
            for who in (P,J,I,L):
                if who!=target:
                    facts.extend([(f["id"],f["statement"],f["state"])
                        for a in reversed(h["协作状态"]["artifacts"]) if a["role"]==who
                        and a.get("intent")!="feedback_respond"
                        for f in a["findings"] if f["id"] in h["协作状态"].get("decision_refs",())][:3])
        given = dict(
            用户提问=text,此前顾问追问=t.get("reply_to",""),
            群聊目标=h["用户目标"][:350],
            已知依据=facts,
            已确认=h["补充条件"][-500:],
            计划=snapshot(old) if old else None,
        )
        prompt = (
            instructions(target)
            + '直接回应用户公开提问，明确哪些结论保留，哪些应修改。计划、拟验收、练习目标和顾问建议一律不能当作用户已掌握的能力。不要把岗位原文片段中没看到的条件等同于完整岗位不存在此条件。没有依据时明确待核实。只输出 JSON {"answer":"通常用二至四个自然段，约200到350字，逐项回应，说明限制和改判条件。编号放refs，正文不用编号或Markdown","refs":["已有判断编号"],"decision":"保留原判或修订或待核实"}。'
        )
        if target==P:
            prompt+="直接回答用户本人这次的顾虑，区分理解设计、团队实践与独立复现。若仅能证明项目存在某能力，明确归属边界。不要把缺少证明解释成没有能力。只用本次可核实的相关判断，refs 必须从已知依据的第一列复制。"
        if t.get("response_scope")=="explain" or t.get("answer_repair"):
            given["本次新增对象"]=t.get("focus") or text[:230]
            prompt+="以本条提问为准，直接对照当前主线与本次提及的对象，不把旧备选当作新问题。已有事实足够时说明取舍和可复用工作。没有直接样本时区分推断与事实。"
        elif t.get("cooperative") and target==I and not re.search("我的|结合我|我更|适合我|分工|我该|我应该|学习|工时",text):
            given=dict(用户提问=text,此前顾问追问=t.get("reply_to",""),已知依据=facts)
            prompt+="只回应行业问题及其证据，分清已上线、内测和计划。避免附带个人评价或排期。"
        if t.get("cooperative") and target==J:
            from .negotiation import comparison,COMPARISON_POLICY
            given["本期方案"]=comparison(h["协作状态"]["artifacts"],h["协作状态"].get("decision_refs",()))
            from .decision_state import RANKING,ranking
            given["上次有效排序"]=ranking(h["协作状态"]["artifacts"],set(h["协作状态"].get("decision_refs",())))
            prompt+=COMPARISON_POLICY+RANKING
            cited={f["id"]:f.get("quote","") for a in h["协作状态"]["artifacts"] for f in a["findings"] if f.get("quote")}
            previous=next((a.get("chat_text") or a.get("artifact",{}).get("speaker_text")
                           for a in reversed(h.get("已有发言",[])) if a.get("role")==target
                           and not a.get("artifact",{}).get("branch")
                           and (a.get("chat_text") or a.get("artifact",{}).get("speaker_text"))),"")
            if previous:
                given["最近公开建议仅用于核对变化"]=previous[:460]
                prompt+="描述此前排序时仅对照最近公开建议，排序相同但理由变化须区分，不能虚构过去的首选。"
            given["可直引原文"]={k:cited[k] for k,_,_ in facts if k in cited}
            prompt+="原文请逐字引用。提炼的岗位判断和个人偏好不充当原文。"
        # Another public answer is not primary evidence. Expose who has
        # answered, retaining the original findings, not their finished prose.
        peers=list(dict.fromkeys(a["role"] for a in h["协作状态"]["artifacts"]
                      if a.get("event")==t.get("event") and a.get("event")
                      and a["role"]!=target and a.get("intent")=="feedback_respond"))
        if peers and t.get("cooperative"):
            given.update(本次分工=target,同一提问已回应的顾问=peers,
                         已答范围仅供去重=[str(a.get("conversation") or a.get("brief",""))[:180]
                              for a in h["协作状态"]["artifacts"] if a.get("event")==t["event"]
                              and a["role"] in peers and not a.get("branch")][-3:])
            prompt+="已有同事回应同一问题。只讲本职范围内新增的判断、依据和实际影响。没有新增依据时说明哪些决定仍可保留及原因，不复述其他顾问的分析。"
        if t.get("answer_repair"):
            given["需要修正的缺口"]=t["reason"]
            given["未通过的答复"]=t.get("rejected_reply","")
            prompt+="原回复未通过验收。只回答遗漏的实际问题，不能复述上次答复；若目标有多种解释，列出具体名称请用户确认。"
        v = workflow_ask(
            model, "dialog.public", prompt, given, dict(given, 已知依据=facts[:6])
        )
        line = str(v.get("answer") or "").strip()
        if not line:
            raise ValueError("未收到公开答复")
        if t.get("answer_repair") and line==t.get("rejected_reply"):
            raise ValueError("补答与被退回答案完全相同，尚未解决用户问题")
        refs = [r for r in (v.get("refs") or []) if r in {f[0] for f in facts}]
        if not refs and facts and t.get("cooperative") and getattr(model,"delivery_enabled",False):
            from .delivery_b import bounded
            binding=bounded(model,"dialog.check",
                '只为答复选择实际支撑判断的事实。只能使用列出的编号，个人项目事实不能证明个人分工。仅输出 JSON {"answered":true,"refs":["编号"]}，不足时返回 false 和空数组。',
                dict(问题=text[:320],答复=line,证据={f[0]:f[1] for f in facts}))
            if binding.get("answered") is True and isinstance(binding.get("refs"),list):
                refs=[r for r in binding["refs"] if isinstance(r,str) and r in {f[0] for f in facts}]
                if refs:t["bound_refs"]=refs
        if t.get("cooperative"):
            original=line
            line=public_answer(line,target,refs,facts)
            if line!=original:
                t["filtered_claims"]=[s for s in re.split(r"(?<=[。！？])",original) if s and s not in line]
        verdict = v.get("decision")
        if verdict not in ("保留原判", "修订", "待核实") or not refs:
            verdict = "待核实"
        reply = Reply(
            answer=line,
            artifact=dict(
                status="done",
                brief=line,
                verdict=verdict,
                proposed_order=v.get("order"),order_reason=v.get("order_reason"),
                findings=[
                    dict(
                        statement=line,
                        state="assumed" if refs else "tentative",
                        evidence_refs=refs,
                    )
                ],
            ),
        )
    else:
        d["intent"] = op
        if op=="revise_profile" and t["kind"]=="ownership" and not t.get("cooperative"):
            first=re.split(r"[。；\n]",text)[0]
            if re.search("自述|负责|由本人|自己|独立",first):
                focus=text.split("；建议")[0][:360] if t.get("cooperative") else first
                text=focus+"。聚焦所述项目，查实现模块、核心函数、测试定义、实际运行结果与本人贡献，勿引用其他课程替代。"
                d["question"]=text
        reply = invoke(
            model, target, text, dict(h, 调度指令=d), personal=personal, dispatch=d
        )
        if (reply.personal or {}).get("trace", {}).get("generation_failed"):
            raise RuntimeError("本轮画像核验未返回有效结果，保留上轮判断后重试")
        if op == "revise_profile":
            from .goal_loop import attach_declaration

            attach_declaration(reply, t)
        reply.dispatch_proposals = []
    for f in reply.artifact.get("findings", []):
        if t.get("graph") and op not in ("boundary","confirm","respond","reschedule","apply_scope","redesign","impact") and f.get("provenance")!="用户自述":
            continue
        if t.get("graph") and op in ("impact","apply_scope","redesign","reschedule"):continue
        f["evidence_refs"] = list(
            dict.fromkeys([t["event"]] + f.get("evidence_refs", []))
        )
    if t.get("kind")=="explore":reply.artifact["branch"]=True
    reply.artifact["event"] = t["event"]
    return reply


def receipt(c, box, t, record):
    with box.lock:
        ev = next(r for r in box.receipts if r["id"] == t["event"])
        a = record["artifact"]
        view = record.get("message", {})
        action = dict(
            role=t.get("executor",t["role"]),
            intent=t["op"],
            turn=record["turn"],
            artifact=a["id"],
            status=a["status"],
            summary=view.get("summary", record["answer"][:180]),
        )
        if a.get("learning"):
            b = a["learning"]["budget"]
            ev["new_budget"] = b
            if not a.get("branch") and t.get("op")=="reschedule" and ev["status"]!="已被更新替代":
                from .decision_state import apply_budget
                apply_budget(c,b,ev["id"])
                route=a["learning"]["routes"][a["learning"]["pick"]]
                ev["delivery_checks"]=dict(direction=route.get("original_name") or route["name"],
                    within_budget=not route["cost"]["shortfall"],resources=bool(a["learning"].get("resources")))
            action["summary"] = f"可用 {b['available']:g} 小时。" + action["summary"]
        ev["actions"].append(action)
        if ev.get("target")==t["role"]:ev["delivery"]["turns"].append(record["turn"])
        tasks = [v for v in c.tasks.values() if v.get("event") == ev["id"]]
        if ev["status"] == "已被更新替代":
            return
        if any(v["status"] in ("partial", "failed", "blocked") for v in tasks):
            ev["status"] = "待核实"
            checks=getattr(c,"answer_checks",{})
            repaired=checks.get(t.get("answer_repair"),{})
            if (t.get("answer_repair") and repaired.get("resolved_by")==t["id"]
                    and checks.get(t["id"],{}).get("answered") is True
                    and all(v["status"] in ("partial","done") and checks.get(v["id"],{}).get("answered")
                            for v in tasks)
                    and any(f.get("state")=="supported" and f.get("quote") and not f.get("quarantined")
                            for f in a.get("findings",[]))):
                ev["status"]="已解释，证据有边界"
            if a.get("forum") and t.get("kind")=="explore" and all(x["status"] in ("partial","done") for x in tasks):
                found={z['role'] for z in c.artifacts if z.get("branch") and z.get("event")==ev["id"] and any(f.get("state")=="supported" and f.get("quote") for f in z.get("findings",[]))}
                requested={x["role"] for x in tasks if x.get("op") in ("compare_roles","compare_industries")}
                if found and requested:
                    ev["status"]="已比较，保留原计划" if requested<=found else "已比较，部分依据待补"
            if a.get("council") and t["status"]=="done" and all(x["status"] in ("partial","done") for x in tasks):
                ev["status"]="已采用，部分依据待补"
            result=ev.get("delivery_checks",{})
            if (result.get("within_budget") and not result["resources"]
                and ev.get("selected_route",result["direction"])==result["direction"]
                and all(v["status"]=="done" or v.get("op")=="reschedule" and v["status"]=="partial" for v in tasks)
                and any(v.get("op")=="reschedule" and v["status"]=="partial" and any(
                    x["id"]==v.get("artifact_id") and x.get("unresolved")==["指定站点内未获得可核实的课程资源"]
                    for x in c.artifacts) for v in tasks)):
                ev["status"]="已采用，学习资源待补"
        elif all(v["status"] == "done" for v in tasks):
            ev["status"] = ("已讨论" if a.get("forum") else "已解释" if a.get("retrospective") else a.get("verdict") or "已采用")
            if ev["kind"]=="preference" and a.get("council") and a["council"].get("preferred") is None:
                ev["status"]="已记录，尚未唯一对应路线"
            for other in box.receipts:
                if other.get("id") in t.get("merged_events",[]):
                    other["status"]="已共同更新"
                    other["actions"].append(dict(action,shared=True))
        else:
            ev["status"] = "复核中"
