"""Review only repeated, grounded decisions. A declined callback is not a goal verdict."""
from .capabilities import live


def protected(t):
    return (t["status"] != "pending" or
            any(t.get(k) for k in ("event","issue","addressed","recheck","finalize_approved",
                                   "search_constraints","peer_probe","op","branch")) or
            t.get("trigger") in ("condition_changed","evidence_conflict","initial_question","finalization"))


def previous_work(c, role, facts):
    """Show the work that already produced the cited decisions, including negative results."""
    history=[]
    for task in reversed(list(c.tasks.values())):
        if task.get("role")!=role or task["status"] not in ("done","partial"):continue
        aid=task.get("artifact_id")
        ids=[k for k,(a,f) in facts.items() if a["id"]==aid]
        if not ids:continue
        a=facts[ids[0]][0]
        history.append(dict(id=aid,action=task["intent"],refs=ids[:6],question=task["question"][:175],
                       outcome=str(a.get("brief") or a.get("speaker_text") or "")[:160],
                       boundary=[str(v)[:90] for v in a.get("unresolved",[])[:2]]))
        if len(history)>=3:break
    return history


def merge_probe(c, t, lead, reason):
    """A common investigation answers both questions and returns to both requesters."""
    if (not lead or lead is t or not reason or protected(t) or protected(lead)
        or lead["role"]!=t["role"] or t["intent"]!=lead["intent"] or t["intent"]!="verify_skill"
        or any(v.get("feedback_return") or v.get("depends_on") or v.get("merged_into") for v in (lead,t))
        or any(t["id"] in (v.get("depends_on") or []) for v in c.tasks.values())
        or len(lead["question"])+len(t["question"])>1400):
        return False
    lead["question"]+=" 另需一起核查："+t["question"]
    lead["basis_refs"]=list(dict.fromkeys(lead["basis_refs"]+t["basis_refs"]))
    for request in t.get("return_requests",[]):
        if request not in lead.setdefault("return_requests",[]):lead["return_requests"].append(request)
    lead.setdefault("merged_probes",[]).append(t["id"])
    t.update(status="replaced",merged_into=lead["id"],resolution_reason=reason[:260])
    c.proposals.append(dict(origin=t["origin"],status="合并",reason=reason[:260],task=lead["id"],
                            turn=len(c.artifacts),proposal=dict(question=t["question"],intent=t["intent"])))
    return True


def inquiry(row):
    """The advisor estimates information gain. No domain keywords or fixed cost threshold."""
    value=row.get("value")
    if not isinstance(value,dict):return {}
    if value.get("access") not in ("now","external","unchanged"):return {}
    fields=("source","effect","alternative")
    if not all(isinstance(value.get(k),str) and value[k].strip() for k in fields):return {}
    return {k:value[k].strip()[:140] for k in ("access",*fields)}


def decisions(c, model, options):
    if not getattr(model,"delivery_enabled",False) or c.graph.pending() or getattr(c,"_delta_disabled",False):
        return False
    if any(t.get("event") or t.get("issue") or t["status"]=="retry_wait" for t in options):return False
    facts={}
    for a in c.artifacts:
        if a.get("branch") or a.get("status") in ("failed","blocked"):continue
        for f in a.get("findings",[]):
            if live(c.graph,f["id"]) and not f.get("quarantined"):
                facts[f["id"]]=(a,f)
    packet=[]
    attempted={}
    eligible={}
    # Do not repeat a review for unchanged input. No reuse across user corrections.
    for t in options:
        if protected(t):continue
        if not (t.get("feedback_return") or t["origin"].startswith("A") or t["origin"]=="问题缺口"):continue
        if t.get("intent","").startswith(("audit_","finalize_","review_")):continue
        refs=set(t.get("basis_refs",[]))
        own=[k for k,(a,f) in facts.items() if a["role"]==t["role"]]
        incoming=[k for k,(a,f) in facts.items() if a["role"]!=t["role"] and (a["id"] in refs or k in refs)]
        if not own or (t.get("feedback_return") and not incoming):continue
        # Every merged source must still have at least one usable finding.
        if t.get("feedback_return") and any(
                a["id"] in refs and a["role"]!=t["role"] and not any(facts[k][0] is a for k in incoming)
                for a in c.artifacts):continue
        if any(r.get("task")==t["id"] for r in c.request_issues):continue
        # A first detailed path is not fulfilled by a preliminary cost comparison.
        if t["intent"] in ("draft_path","revise_path") and not any(
                a.get("learning",{}).get("routes") and not a["learning"].get("comparison_only")
                for a,f in (facts[k] for k in own)):continue
        signature=(t["question"],t.get("reason"),tuple(own),tuple(incoming),str(c.context),
                   tuple(sorted(refs)))
        cache=c.__dict__.setdefault("_decision_inputs",{})
        if cache.get(t["id"])==signature:continue
        cache[t["id"]]=signature
        def brief(keys):
            return {k:facts[k][1]["statement"][:180] for k in keys}
        chosen=list(dict.fromkeys([k for k in own if k in refs or facts[k][0]["id"] in refs][-3:]+own[-6:]))
        if {facts[k][0]["id"] for k in incoming}!={facts[k][0]["id"] for k in incoming[-6:]}:continue
        if t["role"] not in attempted:
            attempted[t["role"]]=previous_work(c,t["role"],facts)
        previous=[r for r in attempted[t["role"]] if r["action"]==t["intent"]]
        if previous:
            chosen=list(dict.fromkeys(chosen+previous[0]["refs"][:3]))
        # Include direct user statements, even when the requester cited only its own research.
        statements=[k for k in own if facts[k][0].get("event")]
        chosen=list(dict.fromkeys(chosen+statements[-2:]))
        eligible[t["id"]]=(t,chosen,incoming[-6:])
        packet.append(dict(merged=bool(t.get("merged_probes")),callback=bool(t.get("feedback_return")),id=t["id"],owner=t["role"],action=t["intent"],question=t["question"][:400],
                           impact=t["reason"][:170],prior=brief(chosen),incoming=brief(incoming[-6:])))
    if not packet:return False
    from .decision_state import active_plan
    from .influence import pending
    data=dict(goal=c.goal,conditions=c.context,completed=attempted,work=packet,current_plan=active_plan(c),
              待评估建议=pending(c),上次阻塞=getattr(c,"stalled",[])[-2:])
    prompt="""逐项对照 completed 中已做过的工作与当前问题，比较决策而非字面。重复请求、另一顾问的追问、措辞或编号变化本身不是新事实。已查同一材料且只能得到证据边界时，引用既有结论并选 adopt，保留未知，不能因此宣称已经掌握或已经证明。缺少个人代码、运行记录时先判断是否有未查的新线索和不同结果会改变的行动；用户将来才可提供的资料写入 reopen。相同任务和约束已有结果时不要仅为确认而 revise。用户新要求、冲突、独立的新来源或未交付内容必须保留。每条理由和重开条件各不超过65字。
已交付结果有完整字段时只需交还原顾问。对只需补充局部内容的修订，在 reason 中列明具体缺失字段。比较和正式稿须区分；保留备选本身不要求多做一套正式计划。不得仅凭不同顾问措辞或未出现的新偏好反复修订同一问题。
逐项判断待办的决策价值。只有 prior 中该顾问已回答同一问题，而且 incoming 没有改变排序、资格、证据可信范围、学习内容、工时、验收或交付要求，才选 adopt，说明相同点并引用双方判断。需要新事实选 investigate，写具体新来源和对选择的影响。需要整合新证据、回应质疑、改变范围或补缺失产物选 revise。结论相同不代表理由、范围与行动相同。不能确认就保留任务。不要替用户作答。
只返回 JSON 对象 {"items":[{"id":"待办编号","decision":"adopt/revise/investigate","prior":["原判断编号"],"incoming":["返回判断编号"],"reason":"具体判断或缺口","reopen":"什么变化会改变决策"}]}。"""
    prompt+=""" 合并的请求须分别考虑所有问题，全部只能暂缓才填 covers_merged=true。对拟补查项附 value 对象，字段 access 取 now（手头有尚未查过且能区分结论的来源）、external（须用户补交或亲自验证）、unchanged（现有来源无法再区分），source 写可获得的具体线索或所缺证据，effect 写查到与查不到分别改变哪项行动，alternative 写无需搜索即可推进的验证或下一步。区别资料能证明项目有功能与用户今天能否独立实现。若关键证据只能将来获得，已有判断已界定范围，选 defer 并给 prior、incoming、reason 和 reopen，保留未知交回请求方。已有信息足以调整建议时选 revise。不要把未知本身当作可检索线索。用户明确要求的调查和尚未交付的成果不能推迟。"""
    prompt+=""" current_plan 是当前正式产物。对已按有效约束完成的排期，旧请求、同预算重排、仅转述已有成本、补强理由而不变更任何任务时选 adopt，引用实际计划及新增依据。确有缺口时写明具体要改的任务和字段。若存在混合问题，分别评估，value.access 依据尚可查且能改变决策的部分，另填 lookup_question 和 pending_boundary 分别表示可查子问题和需本人验证部分。不因作者归属未知而放弃可查的项目事实。"""
    if sum(t["action"]=="verify_skill" for t in packet)>1:
        prompt+=" 同一项目、相同资料范围中可一次核查的个人问题，第一项正常判断，后项可选 merge，另给 target 填前项待办编号。程序会合并两个问题及回传，不能丢掉任何要求。不同项目或不同来源不能合并。"
    error=""
    try:
        value=model.ask_bounded("dispatch.delta",prompt,data,dict(data,completed={
            who:rows[:1] for who,rows in attempted.items()}))
    except (RuntimeError,ValueError,TypeError,KeyError,OSError) as exc:
        from .cancellation import RunStopped
        if isinstance(exc,RunStopped):raise
        error=type(exc).__name__
        last=(getattr(model,"calls",[]) or [{}])[-1]
        if last.get("stage")=="dispatch.delta" and last.get("http_status")==400:
            c._delta_disabled=True
            error="HTTP 400"
        value={}
    rows=value.get("items") if isinstance(value,dict) else None
    log=c.__dict__.setdefault("decision_log",[])
    changed=False
    for key,(t,own,incoming) in eligible.items():
        matches=[r for r in rows if isinstance(r,dict) and r.get("id")==key] if isinstance(rows,list) else []
        row=matches[0] if len(matches)==1 else {}
        old,new=row.get("prior"),row.get("incoming",[])
        def grounded(keys,allowed):
            return isinstance(keys,list) and all(isinstance(k,str) and k in allowed for k in keys)
        value=inquiry(row)
        if value:
            t.update(inquiry=value,inquiry_scope=t["question"])
            if (value["access"]=="now" and t["intent"]=="verify_skill" and not t.get("lookup_scope")
                    and all(isinstance(row.get(k),str) and row[k].strip() for k in ("lookup_question","pending_boundary"))):
                t["lookup_scope"]=t["question"]
                t["question"]=row["lookup_question"][:400]
                t["pending_boundary"]=row["pending_boundary"][:220]
        else:
            t.pop("inquiry",None)
            t.pop("inquiry_scope",None)
        # Only optional fact probes may return a boundary in lieu of a search.
        defer=(row.get("decision") in ("defer","investigate")
               and value.get("access") in ("external","unchanged")
               and t["origin"].startswith("A") and not t.get("feedback_return")
               and t["intent"] in ("verify_skill","verify_premise","verify_job_evidence","verify_industry_evidence")
               and not any(t.get(k) for k in ("required_fields","allowed_hosts","source_type","depends_on"))
               and not any(key in v.get("depends_on",[]) for v in c.tasks.values()))
        ok=((row.get("decision")=="adopt" or defer) and grounded(old,own) and old and grounded(new,incoming)
            and (not incoming or new) and all(isinstance(row.get(k),str) and row[k].strip() for k in ("reason","reopen")))
        if ok and t["intent"] in ("draft_path","revise_path"):
            plan=data["current_plan"]
            budget=c.context.get("effective_budget")
            if (not plan or (budget and any(budget[k]!=plan[k] for k in ("weeks","weekly")))
                    or c.context.get("用户已选方向",plan["route"])!=plan["route"]):
                ok=False
            elif not any(facts[k][0]["id"]==plan["version"] for k in old):
                ok=False
        # A bundled return must account for every contributing artifact.
        if ok and {facts[k][0]["id"] for k in new}!={facts[k][0]["id"] for k in incoming}:ok=False
        # Merges later in this batch must be judged with their complete scope.
        if ok and t.get("merged_probes") and row.get("covers_merged") is not True:ok=False
        if ok and defer:
            row=dict(row,decision="defer",suggested=row["decision"])
            t["deferred"]=dict(reason=row["reason"][:160],reopen=row["reopen"][:160],
                               alternative=value["alternative"],refs=old+new)
        record=dict(task=key,after=len(c.artifacts),question=t["question"],decision=row,adopted=bool(ok),error=error)
        log.append(record)
        if row.get("decision")=="merge" and isinstance(row.get("target"),str) and isinstance(row.get("reason"),str):
            lead=eligible.get(row["target"])
            if lead and list(eligible).index(row["target"])<list(eligible).index(key):
                record["merged"]=merge_probe(c,t,lead[0],row["reason"])
                changed=changed or record["merged"]
        if not ok:continue
        # A resolved task must not bypass a required handoff to its original owner.
        artifact=facts[old[-1]][0]
        if t["intent"] in ("draft_path","revise_path"):
            artifact=next(facts[k][0] for k in old if facts[k][0]["id"]==plan["version"])
        t.update(status="resolved",artifact_id=artifact["id"],resolved_by=old+new,resolution_reason=row["reason"][:300])
        if t.get("return_requests"):
            # Acknowledging an already adopted result must not generate a return to its own sender.
            consumed={facts[k][0]["id"] for k in new}
            for request in t["return_requests"]:
                if (request["artifact"] in consumed and not defer and row.get("decision")=="adopt"
                        and any(facts[k][1].get("evidence_refs") and
                                set(facts[k][1]["evidence_refs"]).intersection(old+[artifact["id"]])
                                for k in new if facts[k][0]["id"]==request["artifact"])):
                    request["already_used"]=artifact["id"]
            c.return_results(t,artifact)
        changed=True
    return changed
