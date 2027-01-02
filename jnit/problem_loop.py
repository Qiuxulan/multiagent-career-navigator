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


def resolve_answered_returns(c, rows):
    """A later reply can fulfil a queued callback; retain the causal evidence."""
    for row in rows if isinstance(rows,list) else []:
        if not isinstance(row,dict) or not row.get("reason"):continue
        task=c.tasks.get(row.get("id"))
        if not task or task["status"]!="pending" or not task.get("feedback_return"):continue
        target=c.tasks.get(task.get("returned_task"),{}).get("artifact_id")
        returned=next((a for a in c.artifacts if a["id"]==target),None)
        if not returned:continue
        supplied=row.get("basis_refs",[])
        refs=[r for r in supplied if isinstance(r,str) and live(c.graph,r)] if isinstance(supplied,list) else []
        for a in c.artifacts[c.artifacts.index(returned)+1:]:
            ids={f["id"] for f in a.get("findings",[])}
            if a["role"]!=task["role"] or not a.get("reconciled") or not refs or not set(refs)<=ids:continue
            returned_ids={f["id"] for f in returned.get("findings",[])}|{target}
            if not any(returned_ids.intersection(f.get("evidence_refs",[])) for f in a["findings"] if f["id"] in refs):continue
            task.update(status="resolved",artifact_id=a["id"],resolved_by=refs,
                        resolution_reason=str(row["reason"])[:300])
            break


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


def review_goal(c,model, *, interim=False):
    _,final=current(c)
    if not c.artifacts:return
    issues=[r for r in c.request_issues if r["status"]=="open"]
    if not interim and final and final.get("goal_checked") and not c.dirty and not issues:
        c.goal_review=dict(ready=True,reason="沿用已经逐项核查且未受新事实影响的结论",gaps=[])
        return
    pending = [dict(id=t["id"],intent=t["intent"], question=t["question"][:250],
                    reason=t["reason"][:300],trigger=t.get("trigger"),
                    requested_by=t.get("origin"),return_required=bool(t.get("return_requests") or t.get("feedback_return")))
               for t in c.tasks.values() if t["status"] == "pending"]
    if (pending and not interim) or c.graph.pending() or any(
            t["status"] in ("running","retry_wait","failed","blocked") for t in c.tasks.values()):
        return
    signature=(interim,tuple((a["id"],a.get("status")) for a in c.artifacts),json.dumps(c.context,ensure_ascii=False,sort_keys=True,default=str))
    if signature==getattr(c,"review_signature",None):return
    c.review_signature=signature
    if not getattr(c,"goal_questions",None) and final and final.get("goal_checks"):
        c.goal_questions=final["goal_checks"]
    from .agenda_memory import compact,stall,fold_return
    arts=[]
    valid_results=set()
    budget_issue=""
    ledger = {}
    for a in c.artifacts:
        if is_final_artifact(a) or a.get("branch"):continue
        arts.append(dict(id=a["id"],role=a["role"],task=a["intent"],
            findings=[dict(id=f["id"],text=f["statement"],product=f.get("product"),state=f.get("state"),provenance=f.get("provenance")) for f in a.get("findings",[]) if live(c.graph,f["id"])],
            unresolved=a.get("unresolved",[])[:4]))
        if arts[-1]["findings"]:
            valid_results.update([a["id"]]+[f["id"] for f in arts[-1]["findings"]])
        plan=a.get("learning",{})
        ids={f["id"] for f in arts[-1]["findings"]}
        if plan.get("routes") and plan.get("budget") and not plan.get("comparison_only") and any(
                f.get("product")=="L03" and f["id"] in ids for f in a.get("findings",[])):
            from .learning import passed
            if "ledger" in plan:
                from .plan_ledger import validate
                try:
                    checked=validate(plan)
                    budget_issue="" if checked==plan["ledger"] else "排期已变更，阶段信息需要同步"
                    if not checked["feasible"] and not plan["routes"][plan["pick"]]["cost"]["shortfall"]:
                        budget_issue="实际排期超出周期"
                except (ValueError,TypeError,KeyError):
                    budget_issue="排期账本与实际任务不符"
            chosen=plan.get("pick",0)
            route=plan["routes"][chosen]
            cost=route["cost"]
            ledger=dict(执行结果=plan.get("edit_result",{}),已核实资源=[x.get("title") for x in plan.get("resources",[])][:5],
                        版本=a["id"],主线=route.get("original_name",route["name"]),
                        阶段成果=plan.get("milestones",[]),
                        实际任务=[[t["id"],t["name"],t["output"][:110],sum(t["minutes"])]
                              for t in plan.get("shared",[])+route["tasks"] if t["id"] not in passed(plan)],
                        周期=plan["budget"].get("weeks"),每周=plan["budget"].get("weekly"),
                        预算上限小时=plan["budget"]["available"],主线含缓冲小时=cost["hours"],
                        主线缺口小时=cost["shortfall"],主线周峰值=cost.get("peak"),
                        备选单独试算不叠加=[dict(方向=r.get("original_name",r["name"]),含缓冲小时=r["cost"]["hours"],
                                       缺口=r["cost"]["shortfall"]) for i,r in enumerate(plan["routes"]) if i!=chosen])
    effective=c.context.get("effective_budget") or {}
    if ledger and effective and (ledger["周期"],ledger["每周"])!=(effective.get("weeks"),effective.get("weekly")):
        budget_issue="排期仍使用旧时间，请依据最新约束复算并保留已完成任务。"
    # Retain the latest decisions per role. Earlier revisions stay addressable
    # without forwarding all prior iterations of the same task on every review.
    visibility=compact(arts,getattr(c,"goal_questions",[]))
    arts=[a for a in arts if a["findings"] or a["unresolved"]]
    for a in arts:
        for f in a["findings"]:
            f["text"]=f["text"][:230]
            if f["product"]=="L08" and ledger and ledger["版本"]==a["id"]:
                f["text"]=f["text"][:60]
    if interim and getattr(c,"goal_questions",[]):
        # Keep cited anchors and the latest work, omit older uncited reasoning during interim checks.
        anchors={k for q in c.goal_questions for k in q.get("basis_refs",[])}
        for a in arts[:-3]:
            for f in a["findings"]:
                if f["id"] not in anchors and a["id"] not in anchors:f["text"]=f["text"][:85]
    selected=c.context.get("用户已选方向")
    if selected and ledger.get("主线")!=selected:
        budget_issue="用户已选方向与当前有效排期不一致，需更新："+selected
    from .influence import pending as pending_impacts,outlook_context
    data=dict(goal=c.goal,conditions=c.context,行业研判=outlook_context(c),待评估的建议=pending_impacts(c),
              近期处理=[(a["role"],v) for a in c.artifacts for v in a.get("responses",[])][-5:],
              无进展记录=getattr(c,"stalled",[])[-3:],仲裁复核=getattr(c,"arbiter_review",None),已采纳=[(d["task"],d["decision"]["reason"][:130]) for d in getattr(c,"decision_log",[]) if d["adopted"] and d["decision"].get("decision")!="defer"][-4:],
              暂缓补查=[t["deferred"] for t in c.tasks.values() if t.get("deferred")
                        and all(live(c.graph,k) for k in t["deferred"]["refs"])][-4:],
              用户插话核对={k:{field:row.get(field) for field in ("role","question","answered","gap","resolved_by")}
                      for k,row in getattr(c,"answer_checks",{}).items()},results=arts, pending=pending,最新有效排期=ledger,排期冲突=budget_issue,
        review="在途复查，仅补未覆盖问题" if interim else "交付前核查",
        questions=[{k:q[k] for k in ("id","question","basis_refs") if k in q} for q in getattr(c,"goal_questions",[])],
        completed=[dict(intent=t["intent"],question=t["question"][:110],status=t["status"]) for t in (getattr(c,"completed_history",[])+list(c.tasks.values()))[-8:]],
        rejected=c.rejected[-4:],request_issues=issues[-4:],
        actions={k:dict(role=v[0],when=v[1]) for k,v in SCENARIOS.items() if k not in FINAL_ONLY})
    prompt="""待评估的建议不是必须发言的任务。评估对用户选择和作品范围的实质影响。影响未解决时把建议的ref列入相关派单basis_refs，必要时由受影响顾问判断。已采纳、已有充分依据或无影响时直接说明理由，无需再确认。不能将已送达等同已采纳。
派单附 goal_id 对应 checks 的问题，涉及任务修订补充 correction 取 scope、budget、resources、acceptance、rebuild 或 explanation，描述要改变哪个字段。优先核对执行结果与已核实资源，文字说明不代表修改。已反复失败时找出阻塞，改用不同方法或保留具体边界。用户给的可用时间是上限，不必用满或额外安排每周任务。只要范围、阶段、验收、投入和实际问题均已解决即可交付。
用户确定执行方向时，执行选择与原职业适配排序可以不同。若旧条件已由有效排期替代，直接更新问题描述，只有存在具体未交付的任务时才再派单。若前一份资料已能说明趋势与局限，要继续调查必须给出新来源和将改变的行动。不能把缺少可比统计本身用作重复搜索的理由。对暂缓补查的事项核对重开条件，条件没有变化时保留边界并给替代验证，不派同义调查。仅在用户明确要求同时完成多条路线时才需要联合核算。主备选择只按主线任务判断预算。只依据最新有效排期核对时间，派单不要转抄旧周次。已在途的回传直接等待其结果，不另开核对待办。每次根据证据独立判断问题是否解决，不能用上一次未关闭作为继续的理由。沿用既有问题编号，不随措辞重编，按用户实际交付要求核对。阶段路径需要正式任务表，试算不代替计划。可用时间是上限，任务无需填满全周期。若有余量，说明自主复盘与改选节点即可。不要为重复确认、润色或未来用户执行的事项派单。已有资料足够时在 checks 说明结论与适用条件。bounded 需引用已尝试的调查结果，写清证据边界及改判条件。缺什么产物只派对应部分。
同时检查用户插话与最终可见回答。缺失的回答要指明对应的新任务。阶段成果已有时直接引用，不要求将规划表作为学生作业。已有任务、验收和时间若不一致必须提出具体修复。只按用户本人的实际要求核对。已有真实样本和边界时，未取得宏观统计、确认在招资格或完成尚待实践的验证不阻塞用户没有提出的要求。逐项检查用户原问题是否得到有依据的回答。按问题完成情况派单，不以角色齐全、轮数或固定报告顺序判断。
若用户指定职业目标，区分其执行选择和顾问基于证据的推荐排序。核查当前方案能否服务新目标，能复用就给出依据，有差异只修订受影响的工作。未回应新目标或沿用冲突预算时不可判定完成。
不把顾问自行扩大的全市岗位总量统计或全部代码作者审计当作用户原任务的硬条件。已有可核实样本可作带范围限制的比较。
pending 内在途任务无需重派。如用户原问题均已回答或有边界，剩余在途项只是重复、扩展或可选验证，返回 ready=true，额外给 "defer":[{"id":"在途任务编号","reason":"为什么不影响原目标"}]。逐项说明。明确要求的任务、冲突、回传和条件变更不得推迟。用户只询问方向时别自行扩大成详细作品排期或执行作品。
判断请求必要性必须同时看pending的question和reason。请求方已说明不同结果会改变候选、先修或投入时，不得仅将问题改称“背景信息”就结束；先完成请求并回传，或指出哪条后续有效证据已消除了该决策依赖。
request_issues是未成功入队的协作请求，不是已核查的证据边界。对每项返回request_resolutions数组：{"id":"R编号","decision":"retry/close","reason":"处理理由","basis_refs":["有效依据"],"request":{完整修正后的派单}}。有效且影响选择的请求用retry；仅重复、无关或已有结果明确回答时才close并引用依据。不得因字段错误、调用失败或没有进入队列就认为问题已解决。
若在途回传已被同一顾问后来的实际修订回答，可返回answered_returns数组，每项含id、basis_refs、reason，引用该顾问后来的修订判断，解释如何回答原问题。这是合并已完成的回应，不是延后必要回传；没有实际回应时不能关闭。
按职责拆分任务：岗位样本和门槛交职业匹配，行业前景和风险交行业分析，个人已有基础交个人分析，学习先修、投入和阶段安排交学习规划。不要让学习规划代替行业或职业检索；多个维度影响排序时分别派单，已有结果则复用。学习成本或行业结果改变候选可行性后，让职业匹配修订排序；排序影响计划后让学习规划修改受影响阶段，不必重写全部报告。
尚未比较投入、行业变化等用户明确或决策必需的问题应尽早纳入，不必等待其余细节。若已有部分结论，说明仍缺哪一项会改变决策的新事实。无变化不再追问同一事实。
第一次将用户实际要求列成2至6个简短问题；后续保留 questions 中的问题编号，更新其完成情况，不删除尚未回答的问题。
返回 JSON {"ready":false,"reason":"本轮完成或未完成的具体理由","checks":[{"id":"Q1","question":"用户要求的问题","status":"answered/open/bounded","basis_refs":["真实结果编号"],"reason":"证据如何回答；或为什么只能保留边界"}],"tasks":[{"intent":"允许动作","question":"待核查的具体问题","reason":"会改变哪个判断","trigger":"blocking_gap","basis_refs":["真实编号"]}]}。
answered必须引用已完成结果，bounded仅用于资料或公开证据确实无法支持、已尝试核查且明确保留的边界。尚有可执行且会改变选择的请求不能归为bounded。
所有原问题均answered或bounded，且无必要待办时才ready=true。已有一次用户补充或回调不代表整场完成。
对已经取得的结论，除非有会改变建议的新反证，保留适用边界后结束，不要追加用户没有要求的精确数量、逐公司投递资格、个人分工证明或项目逐项实测。核查请求需说明不同结果分别采取什么行动。
如已有岗位或行业材料足以完成比较，仅缺排序或修订时，任务中填 "reuse":true 并列出实际使用的依据。需要新增外部事实时填 false。已有合理约定的工作不要重做贡献审计。
每个 open 项给出 effect 说明何种新证据会影响何项判断。独立且可行动的决策前提应在 tasks 各自提出并携带 goal_id，不因已有别的待办延后入队。行业变化若影响选择，明确其对推荐或作品范围的影响，允许相关顾问独立提出核查和反证。如果仲裁请求复核，检查真正缺口和可复用证据。不要求行业、岗位或学习按固定顺序介入。不重复完整报告，不因某技能未出现在初读摘录就认定没有材料。
有目录主题线索且能力会改变选择时可请求个人分析深读；用户提供项目默认核心参与、课程默认掌握大部分，不能仅因缺少逐模块分工就把整份画像判为未完成。独立实现声明另行核对。用户不回答普通未知时可保留明确假设继续协作。
同一问题已经查过且没有新依据，不改写措辞重复搜索。派单失败、格式错误或调用上限不能当作问题已解决。
时间以最新有效排期为准，含缓冲小时已包含机动。文字建议删减不等于已经重排。用户要求限时完成作品且主选仍有缺口时，优先审查是否能减少交付范围；确实不可行须说明边界与最低投入。不要把备选路线的缺口当成主线缺口。
已有证据能限定方向前景时，除非用户要求或结论依赖，不扩展为全行业同口径连续多年统计。
学习规划提前比较先修与长期投入，有具体矛盾才交叉审查。仅当用户要求阶段计划时才安排详细学习方案。
"""
    try:
        value=workflow_ask(model,"dispatch.frontier",prompt,data,data)
        if not isinstance(value,dict):raise ValueError("目标核查格式错误")
    except (RuntimeError,ValueError,KeyError,TypeError,AttributeError) as exc:
        c.goal_review=dict(ready=False,gaps=["目标完成核查未成功，保留已完成成果"],error=type(exc).__name__)
        c.goal_reviews=getattr(c,"goal_reviews",[])+[dict(c.goal_review)]
        return
    for resolution in value.get("request_resolutions",[]) if isinstance(value.get("request_resolutions"),list) else []:
        if not isinstance(resolution,dict) or not resolution.get("reason"):continue
        issue=next((r for r in issues if r["id"]==resolution.get("id")),None)
        if not issue:continue
        if resolution.get("decision")=="retry" and isinstance(resolution.get("request"),dict):
            task=c.add(resolution["request"],issue["origin"])
            if task:issue.update(status="recovered",task=task["id"],resolution_reason=str(resolution["reason"])[:300])
        elif resolution.get("decision")=="close":
            refs=resolution.get("basis_refs",[])
            if isinstance(refs,list) and refs and any(r!="USER_GOAL" for r in refs) and all(isinstance(r,str) and r in c.refs for r in refs):
                issue.update(status="closed",basis_refs=refs,resolution_reason=str(resolution["reason"])[:300])
    resolve_answered_returns(c,value.get("answered_returns"))
    pending=[v for v in pending if c.tasks[v["id"]]["status"]=="pending"]
    checks=[];valid=c.refs
    for row in value.get("checks",[]) if isinstance(value.get("checks"),list) else []:
        if not isinstance(row,dict) or not row.get("id") or not row.get("question"):continue
        state=row.get("status")
        refs=row.get("basis_refs",[])
        refs=[r for r in refs if isinstance(r,str) and r in valid] if isinstance(refs,list) else []
        if state not in ("answered","open","bounded"):state="open"
        if state in ("answered","bounded") and not valid_results.intersection(refs):state="open"
        if state=="bounded" and not row.get("reason"):state="open"
        checks.append(dict(id=str(row["id"])[:20],question=str(row["question"])[:250],status=state,
                           basis_refs=refs,effect=str(row.get("effect",""))[:160],reason=str(row.get("reason",""))[:300]))
    old=getattr(c,"goal_questions",[])
    for row in old:
        if row["id"] not in {v["id"] for v in checks}:checks.append(dict(row,status="open",reason="本轮尚未复核此问题"))
    c.goal_questions=checks
    added=[]
    prior_stalls=len(getattr(c,"stalled",[]))
    proposed=value.get("tasks",[]) if isinstance(value.get("tasks"),list) else []
    for proposal in proposed:
        if not isinstance(proposal,dict) or proposal.get("intent") in FINAL_ONLY:continue
        if fold_return(c,proposal):continue
        if stall(c,proposal,checks):continue
        key=proposal.pop("_frontier_key",None)
        task=c.add(proposal,"问题缺口")
        if key and task:c._frontiers[key]=task["id"]
        if task and isinstance(proposal.get("goal_id"),str) and proposal["goal_id"] in {x["id"] for x in checks}:
            task["goal_id"]=proposal["goal_id"]
        if task:
            if proposal.get("reuse") is not False and reusable_comparison(c,task, proposal.get("reuse")):
                task["reuse_evidence"]=True
            added.append(task["id"])
    unanswered=[v["question"] for v in checks if v["status"]=="open"]
    unresolved_requests=any(r["status"]=="open" for r in c.request_issues)
    recovered_work=any(t["status"] in ("pending","running","retry_wait") for t in c.tasks.values() if any(r.get("task")==t["id"] for r in c.request_issues))
    if budget_issue:unanswered.append(budget_issue)
    covered = value.get("ready") is True and bool(checks) and not unanswered and not proposed and not added and not unresolved_requests and not recovered_work
    deferred = {}
    if covered and interim and pending and isinstance(value.get("defer"),list):
        # The model may retire discretionary follow-ups only with an explicit
        # reason for every outstanding item and a grounded answer to the goal.
        reasons={r["id"]:r["reason"].strip()[:220] for r in value["defer"]
                 if isinstance(r,dict) and isinstance(r.get("id"),str)
                 and isinstance(r.get("reason"),str) and r["reason"].strip()}
        candidates=[c.tasks[v["id"]] for v in pending]
        if (any(q["status"]=="answered" for q in checks)
                and all(t["id"] in reasons and (t["origin"].startswith("A") or t["origin"]=="问题缺口")
                    and not any(t.get(k) for k in ("addressed","issue","event","recheck","feedback_return","search_constraints"))
                    and t.get("trigger") not in ("blocking_gap","evidence_conflict","condition_changed","initial_question")
                    for t in candidates)):
            for t in candidates:
                deferred[t["id"]]=reasons[t["id"]]
                t.update(status="replaced", deferred_reason=reasons[t["id"]])
    ready=covered and (not interim or not pending or bool(deferred))
    gaps=unanswered or (["必要协作请求未能进入队列，尚不能判定完成"] if proposed and not added else [])
    if not checks:gaps.append("尚未逐项核对用户要求")
    if unresolved_requests:gaps.append("仍有未处理的协作请求，不能将派单失败当作已解决")
    c.goal_review=dict(visibility=visibility,ready=ready,interim=interim,deferred=deferred,reason=str(value.get("reason",""))[:400],checks=checks,gaps=gaps,tasks=added)
    c.goal_reviews=getattr(c,"goal_reviews",[])+[dict(c.goal_review,artifacts=[a["id"] for a in c.artifacts])]
    if ready:_queue_synthesis(c,c.goal_review["reason"])
    elif (not interim and not added and len(getattr(c,"stalled",[]))>prior_stalls
          and not getattr(c,"checking_stall",False)):
        # Give the arbiter the refusal and actual ledger once for this decision.
        # It may accept, change the investigation, or identify an unresolved boundary.
        c.checking_stall=True
        c.review_signature=None
        try:review_goal(c,model)
        finally:c.checking_stall=False


def reusable_comparison(c,task,requested=None):
    """Allow synthesis only with live sources for this role and no new search mandate."""
    if task["intent"] not in ("compare_roles","compare_industries") or task.get("search_constraints"):
        return False
    import re
    q = task["question"]
    if requested is not True and not re.search("综合|基于已有|根据此前|已有.*排序|仅依据|结合现有",q):
        return False
    if re.search("联网|搜索|补查|新样本|补齐|补充.*(?:岗位|样本|检索)|重新查",q):
        return False
    refs = set(task["basis_refs"])
    eligible = [a for a in c.artifacts if not a.get("branch") and a["role"]==task["role"]]
    return any((a["id"] in refs or f["id"] in refs) and live(c.graph,f["id"])
               and f.get("state")=="supported" and f.get("quote")
               for a in eligible for f in a.get("findings",[]))


def reconcile_return(model, history, dispatch):
    """Reconcile a peer role's returned artifact without triggering redundant web searches."""
    state = history["协作状态"]
    role = dispatch["role"]
    good = set(state.get("decision_refs", []))
    basis = set(dispatch.get("basis_refs", []))
    original, returned = [], []
    background = {}
    capacity = {}
    req_art = dispatch.get("request_artifact")
    for a in state["artifacts"]:
        if is_final_artifact(a) or a.get("branch"):
            continue
        rows = [dict(id=f["id"], role=a["role"], product=f.get("product"),
                     text=f["statement"][:220], state=f.get("state"))
                for f in a.get("findings", []) if f["id"] in good and not f.get("boundary")]
        if a.get("learning",{}).get("routes") and any(r.get("product")=="L03" for r in rows):
            from .learning import joint_cost
            capacity=joint_cost(a["learning"])
        linked = [r for r in rows if r["id"] in basis]
        if (req_art and a["id"] == req_art) or (not req_art and a["role"] == role and (linked or a["id"] in basis)):
            original.extend(linked or rows)
        elif a["id"] in basis or linked:
            returned.extend(linked or rows)
        else:
            background.setdefault(a["role"], []).extend(rows)
    # Reserve space per role. Recent updates must not erase the original samples.
    context = {}
    for who, facts in background.items():
        if facts:
            context[who] = facts[:1] + facts[1:][-2:]
    def balanced(rows, limit):
        if len(rows)<=limit:return rows
        from itertools import zip_longest
        batches = {}
        for r in rows:batches.setdefault(r["role"],[]).append(r)
        return [r for batch in zip_longest(*batches.values()) for r in batch if r][:limit]
    if state.get("experiment")=="no_summary":context={}
    original, returned = balanced(original,10), balanced(returned,10)
    industry=state.get("industry_evidence") or {}
    valid_ids = {r["id"] for rows in [original, returned, *context.values()] for r in rows}
    valid_ids.update(set(industry.get("evidence",{})) & set(good))
    allowed_actions = {k: v[0] for k, v in SCENARIOS.items() if k not in FINAL_ONLY}
    data = dict(
        用户目标=history["用户目标"][:800],
        角色=role,
        回调任务=dispatch["question"][:1500],
        合并回应=dispatch.get("consumed_requests",[]),当前约束=dispatch.get("planning_context") or state.get("planning_context", {}),用户补充=history.get("补充条件",""),
        本人上一版原话=(state.get("positions",{}).get(role) or {}).get("judgment",""),
        既有有效判断=context,行业研判=industry,
        路线合并预算=capacity,
        原判断=original[:10],
        对方返回依据=returned[:10],
        允许的后续动作=allowed_actions,
    )
    prompt = instructions(role) + """
合并回应中的问题必须逐项核对，按一个最新排序说明有何改变。你之前向另一位顾问提出了协作请求，或收到影响当前方向排序的跨角色新依据。请结合当前约束、既有有效判断、原判断与对方返回依据核对并修订你的结论，不要编造新的外部事实，也不要重复常规搜索。
如果对方返回改变了你的方向排序、门槛判断、可行性或适用边界，明确写出修订后的判断和变化；如果对方证据不足或未改变结论，明确说明保留原判断及剩余边界。
若每条路线单独可行但合计超过预算，必须二选一，禁止建议并行完成。answer 和 statement 一律用自然语言指明哪个项目、哪项门槛或哪条返回，内部编号只放 evidence_refs。只为确认能否免修、细化个人分工或补充一次练习时默认先测。已有目录线索且能力足以改变方向选择时才请求定向深读。仅在确实需要下游采取明确行动（如按新排序生成详细排期 draft_path 或核查新行业前提）时，才在 dispatch_proposals 提出至多一项后续任务（intent 严格使用 允许的后续动作 英文键名），否则填空数组。
返回 JSON {"answer":"2至3句自然中文，说明采纳了对方哪条依据、原判断如何修订或保留","findings":[{"statement":"修订或确认后的判断，不超过120字","evidence_refs":["输入中的真实编号"]}],"changes":["具体变化或维持原因"],"unresolved":["保留的边界"],"dispatch_proposals":[]}。"""
    if dispatch.get("deferred"):
        data["暂缓原因与替代验证"]=dispatch["deferred"]
        prompt+="已有资料不能解答的部分保留为未知，给出可行的验证动作和改变建议的条件，不把验证计划写成已经完成。"
    if dispatch.get("reuse_evidence"):
        prompt+="\n本轮复用已有材料，直接完成当前业务判断或说明已核查的适用边界。不必假设有人提问或回复。"
    prompt+="不要将新增理由误报为排序改变。上次有效排序优先于回忆或旧摘要。不得把已解决的任务再派回给对方。比较本人上一版原话、返回证据和当前约束，回应对方的具体问题。若保留原判，说明来自谁的发现为何不足以改变行动，不再原样复述排序。"
    from .negotiation import comparison,COMPARISON_POLICY,assess_change
    from .decision_state import ranking
    data["上次有效排序"]=ranking(state["artifacts"],good)
    data["当前准备方案"]=comparison(state["artifacts"],good)
    prompt+=COMPARISON_POLICY+"""
有原判断和对方返回时附 impact 对象。kind 取 retain（保留）、strengthen（理由加强）、revise（改变行动或判断）、challenge（有证据的质疑）；prior 和 incoming 各填原判断与对方返回的一个编号，在 findings 引用实际用到的返回。before、after、why 分别写原行动、新行动、证据影响，各限40字。不为协作制造分歧。"""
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
    answer = clean(value.get("answer")) if isinstance(value, dict) else ""
    if not findings and returned and not getattr(model,"delivery_enabled",False):
        fallback_ref = returned[0]["id"]
        fallback_text = returned[0]["text"]
        answer = fallback_text
        findings = [dict(statement=fallback_text[:280], evidence_refs=[fallback_ref], state="assumed")]
    if not answer:
        answer = findings[0]["statement"] if findings else "关于“"+dispatch["question"]+"”，没有可用于复核的有效判断。"
    changes = [clean(x)[:200] for x in (value.get("changes") or []) if clean(x)] if isinstance(value, dict) else []
    unresolved = [clean(x)[:200] for x in (value.get("unresolved") or []) if clean(x)] if isinstance(value, dict) else []
    proposals = value.get("dispatch_proposals", []) if isinstance(value, dict) and isinstance(value.get("dispatch_proposals"), list) else []
    return Reply(
        answer=answer,
        artifact=dict(status="done" if findings else "partial", brief=answer[:220], message=answer,
                      findings=findings, changes=changes, unresolved=unresolved, reconciled=True,
                      impact=assess_change(value,findings,original,returned) if isinstance(value,dict) else {}),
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
                reserve_unit="reserve 为净任务工时的百分比。以下总工时已包含缓冲，不重复计算。",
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
