"""Run standalone roles or an evidence-referenced dynamic work queue."""
from dataclasses import asdict
from copy import deepcopy
from . import live
from time import perf_counter

from .agents import ROLES,invoke
from .coordinator import Coordinator
from .model import ServiceUnavailable
from .cancellation import check_stop
from .deliverables import assemble, publish


def metrics(calls,seconds):
    return dict(seconds=round(seconds,3),
                input=sum(c.get('usage',{}).get('prompt_tokens',0) for c in calls),
                output=sum(c.get('usage',{}).get('completion_tokens',0) for c in calls),
                max_input=max((c.get('usage',{}).get('prompt_tokens',0) for c in calls),default=0),
                searches=sum(bool(c.get('tool')) and not c.get('cached') for c in calls),
                cache_hits=sum(bool(c.get('cached')) for c in calls),
                truncated=sum(c.get('finish_reason')=='length' for c in calls),
                retries=sum(c.get('attempt',1)>1 for c in calls))


def limit_outcome(gaps, budget_reached):
    """A stop prevents new work. It cannot undo an already verified delivery."""
    if gaps:
        reason = "达到累计用量停止线，保留未完成任务" if budget_reached else "达到执行上限，未自动认定任务完成"
        return "turn_limit", reason
    return "completed", "必要工作与转交目标均已完成"+("，已达到累计用量停止线" if budget_reached else "")


def discussion_view(records):
    result=[]
    for record in records:
        item={k:v for k,v in record.items() if k not in ('personal','message','metrics','chat_text')}
        if record.get('personal'):
            item['personal']={'claims':record['personal'].get('claims',[]),'gaps':record['personal'].get('gaps',[])}
        result.append(item)
    return result


def run(model,goal,*,role=None,first_role='个人分析',max_turns=None,context=None,
        on_turn=None,on_start=None,on_recovery=None,materials=None,personal=None,resources=None,names='',min_handoffs=0,inbox=None,prior=None,policy=None,after_artifact=None,token_limit=None,checkpoint=None,prior_evidence=None,strategy=None,prior_tasks=None):
    if max_turns is not None and (type(max_turns) is not int or max_turns<1):raise ValueError('轮数应为正整数')
    if type(min_handoffs) is not int or min_handoffs<0:raise ValueError('最低转交数不能小于零')
    current=role or first_role
    if current not in ROLES:raise ValueError('未知角色：'+current)
    if not role and max_turns is not None and max_turns<=min_handoffs:raise ValueError('轮数上限至少要比最低转交数多一轮')
    result=dict(goal=goal,mode='single' if role else 'group',turns=[],status='running')
    if personal is None:
        from .personal import PersonalSession
        personal=PersonalSession(materials,resources=resources,names=names)
    # Materials are prepared only when personal analysis is actually dispatched.
    previous=list(context or [])
    coordinator=Coordinator(goal,min_handoffs) if not role else None
    if policy and coordinator and (not prior or (policy=="quality" and prior_evidence)):
        from .agenda import Agenda
        coordinator=Agenda(goal,min_handoffs,policy)
    cooperative=bool(not role and strategy in ("dynamic","fixed"))
    if cooperative:
        from .cooperation import Collaboration,restore_pending
        coordinator=Collaboration(goal,strategy)
        coordinator.has_personal_materials=bool(getattr(personal,"resources",None))
        # The baseline changes task ordering only, not feedback understanding.
        coordinator.router=model
        coordinator.experiment=getattr(model,"experiment","")
        coordinator.dialogue_enabled=bool(getattr(model,"ask_bounded",None))
    graph=getattr(coordinator,"graph",None)
    channel=inbox if coordinator and hasattr(inbox,"take") else None
    carried=deepcopy(prior or [])
    offset=max((t.get("turn",0) for t in carried),default=0)
    started=perf_counter()
    result["attempts"]=[]
    active=None
    if coordinator:
        from .learning import want_review
        coordinator.rechecking=want_review(goal)
        if checkpoint:
            from .restore import restore
            active=restore(coordinator,channel,model,checkpoint,result)
        elif carried and channel:
            live.seed(coordinator,carried)
            if graph and prior_evidence:
                from .capabilities import resume_board
                resume_board(coordinator,carried,prior_evidence)
                if cooperative:
                    coordinator.group_no=max((t["artifact"].get("discussion_turn",t["turn"]) for t in carried),default=0)
                    restore_pending(coordinator,channel,prior_tasks)
            live.enqueue(coordinator,channel,channel.take())
        elif cooperative and getattr(personal, "shared_profile", None):
            from .profiles import seed_profile
            if channel:
                from .revisions import effective
                coordinator.active_scopes = effective(channel.receipts)
            carried = seed_profile(coordinator, personal.shared_profile, personal.shared_research,
                                   deep_read=bool(getattr(personal, "resources", None)))
            if channel:
                live.enqueue(coordinator, channel, channel.take())
        elif cooperative:
            has_raw_materials = bool(getattr(personal, "resources", None))
            has_any_profile = bool(has_raw_materials or getattr(personal, "shared_profile", None))
            coordinator.opening(current, has_materials=has_any_profile)
            coordinator.has_personal_materials = has_raw_materials
        else:coordinator.opening(current)
        imports = [t for t in carried if t.get("imported")]
        if imports:
            result["imports"] = imports
            previous = [t for t in imports if t["role"] != "个人分析"] + previous
        if not checkpoint:active=coordinator.choose(model)
    # Interactive sessions finish through the coordinator. Benchmarks can opt into a bound.
    def at_limit():
        return max_turns is not None and len(result["turns"]) >= max_turns

    while (role and not result["turns"]) or (active and not at_limit()):
        check_stop()
        if channel:
            if cooperative and active.get("joint") and hasattr(channel,"wait_for_decision"):
                from .goal_loop import current as last_pair
                if not coordinator.scoped_only or channel.pace=="confirm":
                    channel.wait_for_decision(last_pair(coordinator)[0])
            changes=channel.take()
            if changes:
                live.enqueue(coordinator,channel,changes)
                if cooperative and (active.get("joint") or any(e.get("target") for e in changes)) and active["status"]!="replaced":
                    active["status"]="pending"
                    coordinator.decisions[-1]["deferred"]=True
                    active=coordinator.choose(model)
                elif active.get("event") and active["status"]=="replaced":
                    active=coordinator.choose(model)
                elif not active.get("event") and (result["turns"] or any(e.get("target") for e in changes)):
                    active["status"]="pending"
                    coordinator.decisions[-1]["deferred"]=True
                    active=coordinator.choose(model)
        if cooperative and not active:break
        if token_limit and coordinator:
            # A frontier review and selection can consume the remaining budget
            # after the previous actor finished. Preserve the choice for resume.
            used=metrics(getattr(model,"calls",[]),0)
            if used["input"]+used["output"]>=token_limit:
                active["status"]="pending"
                result["status"]="turn_limit"
                coordinator.stop_reason="调度后达到累计用量停止线，保留未执行任务"
                break
        number=offset+len(result['turns'])+1
        task=active['question'] if active else goal
        current=active['role'] if active else role
        start=perf_counter()
        if on_start:on_start((active or {}).get("executor",current),task)
        history={'用户目标':goal,'已有发言':discussion_view((previous if context is not None else carried)+result['turns'])}
        if cooperative and result.get("imports"):
            from .profiles import visible_history
            history["已有发言"] = visible_history(history["已有发言"], coordinator)
        if role:
            history["_independent"]=True
            if role in ("职业匹配","行业分析"):
                history["_previous_market"]=next((t["artifact"]["independent"] for t in reversed(previous)
                    if t.get("role")==role and t.get("artifact",{}).get("independent")),{})
        if graph and getattr(graph,"quality",False) and coordinator.scoped:
            rows={a['id']:a for a in coordinator.artifacts}
            for entry in history['已有发言']:
                if entry.get("artifact",{}).get("id") in rows:
                    entry["artifact"]=rows[entry["artifact"]["id"]]
        if inbox:
            inbox.before(current,task,history)
            history["补充条件"],shared_count=inbox.context()
            if coordinator and history["补充条件"]:
                coordinator.context["用户确认的补充"]=history["补充条件"]
        if graph:
            active['graph']=True
            # Hide superseded and quarantined judgments from the next actor.
            for item in history["已有发言"]:
                art=item.get("artifact",{})
                if any(graph.nodes.get(f.get("id"),{}).get("held") or f.get("state")=="superseded" for f in art.get("findings",[])):
                    item["answer"]="仅可使用下列仍有效的结构化判断"
        if coordinator:
            history['调度指令']=dict(active,user_goal=goal,planning_context=coordinator.context)
            history['协作状态']=coordinator.view()
        call_start=len(getattr(model,'calls',[]))
        def record_attempt(ok,body_end,body_stop,attempt_task=active):
            # A deferred failure can already have selected the following task.
            calls=getattr(model,'calls',[])
            m=dict(turn=number,role=current,executor=(attempt_task or {}).get("executor",current),intent=attempt_task['intent'] if attempt_task else "single",
                   task_id=attempt_task['id'] if attempt_task else "single",ok=ok,start=call_start,end=len(calls),
                   actor=metrics(calls[call_start:body_stop],body_end-start),
                   dispatch=metrics(calls[body_stop:],perf_counter()-body_end))
            result["attempts"].append(m)
            return m
        try:
            if cooperative:
                from .agenda_memory import reuse_decision
                reuse_decision(coordinator,model,active)
            if cooperative and active.get("op")=="exchange":
                from .discourse import exchange
                reply=exchange(model,active,history)
                if active.get("event"):reply.artifact["event"]=active["event"]
            elif cooperative and active.get("joint"):
                from .council import decide
                reply=decide(model,history,active)
                if active.get("event"):reply.artifact["event"]=active["event"]
            elif cooperative and active["intent"] in ("audit_fit","audit_recommendation","audit_plan"):
                from .problem_loop import audit_draft
                reply=audit_draft(model,history,active)
            elif cooperative and not active.get("event") and not active.get("issue") and (
                active.get("reuse_evidence")
                or ((active.get("feedback_return") or active.get("closure_reconcile")) and current in ("个人分析","职业匹配","行业分析"))
                or (active["intent"]=="revise_candidates" and current=="职业匹配"
                    and any(a["role"]=="职业匹配" and a["intent"] in ("compare_roles","check_requirements","check_role","revise_candidates")
                            for a in coordinator.artifacts))
            ):
                from .problem_loop import reconcile_return
                reply=reconcile_return(model,history,active)
            elif graph and active.get("issue"):
                reply=graph.resolve(model,active)
            elif active and active.get("event"):
                reply=live.execute(model,active,history,personal)
            else:
                reply=invoke(model,current,task,history,personal=personal,dispatch=history.get('调度指令'))
            if graph and getattr(graph,'quality',False) and (reply.personal or {}).get("trace",{}).get("generation_failed"):
                raise RuntimeError("画像核查未完成，将重新尝试")
            reviewed_live=bool(graph and getattr(graph,"quality",False) and getattr(model,"peer_policy",None)=="C")
            if graph and not cooperative and (not reviewed_live or any(x["id"] not in graph.checked for x in graph.events)) and not active.get('issue') and (not active.get("event") or
                 (getattr(graph,"quality",False) and active.get("op") in ("impact","reschedule","redesign"))):
                graph.turn=number
                review=graph.inspect(model,current,number)
                if review:
                    reply.artifact["peer_review"]=review
                    for ident in review['raised']:
                        i=next(i for i in graph.issues if i['id']==ident)
                        reply.answer+="\n\n**质疑 "+i['target']+"** "+i["reason"]+"。"+i["impact"]
            body_end,body_stop=perf_counter(),len(getattr(model,'calls',[]))
        except (ValueError,RuntimeError,KeyError,TypeError,IndexError) as error:
            check_stop()
            body_end,body_stop=perf_counter(),len(getattr(model,'calls',[]))
            if coordinator:
                fatal=isinstance(error,ServiceUnavailable)
                event=coordinator.record_failure(active,error,retry=not fatal and
                                                 isinstance(error,(RuntimeError,ValueError)))
                event['call_range']=[call_start,len(getattr(model,'calls',[]))]
                if on_recovery:on_recovery(dict(event))
                if not fatal:
                    active=coordinator.choose(model)
                    record_attempt(False,body_end,body_stop)
                    if active:
                        continue
                    coordinator.stop_reason='本轮可用工作已结束，仍有任务执行失败，保留已有结果'
                    who="、".join(getattr(error,"failed_roles",[])) or event.get("executor",current)
                    result.update(status='needs_revision',error=who+'未完成：'+str(error),failed_role=who)
                    break
                coordinator.stop_reason=str(error)
            record_attempt(False,body_end,body_stop)
            result.update(status='error',error=str(error),failed_role="、".join(getattr(error,"failed_roles",[])) or active.get("executor",current))
            break
        record=dict(turn=number,role=current,input_task=task,**asdict(reply))
        quality=bool(graph and getattr(graph,"quality",False))
        if inbox:
            if not quality:inbox.observe(current,reply.artifact,reply.answer)
            record['shared_count']=shared_count
        result['turns'].append(record)
        if role:
            from .delivery_b import speak
            speak(model,None,record)
            body_end,body_stop=perf_counter(),len(getattr(model,"calls",[]))
            result['status']='single_completed'
            record['metrics']=record_attempt(True,body_end,body_stop)
            publish(record)
            if on_turn:on_turn(record)
            break
        if len(result['turns'])>1:
            previous_turn=result['turns'][-2]
            intended=previous_turn.get('next_dispatch')
            if intended and intended['id']!=active['id']:
                previous_turn.update(initial_next_dispatch=intended, next_dispatch=dict(active),
                                     next_role=current, task=task, reason=active['reason'])
        record['dispatch']=dict(active)
        record['proposed_next_role']=reply.next_role
        if channel and isinstance(reply.artifact,dict) and reply.artifact.get("learning"):
            newest=next((e for e in reversed(channel.receipts) if "time" in e.get("intents",[e["kind"]]) and e["actions"]),None)
            if active.get("kind")=="time":newest={"id":active["event"]}
            if newest:
                for f in reply.artifact.get("findings",[]):
                    if f.get("product")=="L03":
                        f["evidence_refs"]=list(dict.fromkeys([newest["id"]]+f["evidence_refs"]))
        record['artifact']=coordinator.ingest(active,reply,number)
        if cooperative:
            record['discussion_turn']=record['artifact']['discussion_turn']
            record['receipt_only']=record['artifact'].get('receipt_only',False)
            record['speaker']=record['artifact'].get('speaker',current)
        if reviewed_live:
            from .live_review import after_ingest
            after_ingest(coordinator,model,active,record["artifact"],number)
            body_end,body_stop=perf_counter(),len(getattr(model,'calls',[]))
        if graph:
            if record["artifact"].get("approved_text"):
                record["answer"]=record["artifact"]["approved_text"]
            if quality and inbox:
                inbox.anchor=number
                inbox.observe(current,record["artifact"],record["answer"])

            if cooperative:
                from .delivery_b import speak,audit_response
                speak(model,coordinator,record)
                audit_response(coordinator,model,record)
                body_end,body_stop=perf_counter(),len(getattr(model,"calls",[]))
            record["selection"]=deepcopy(coordinator.decisions[-1])
            if after_artifact:after_artifact(coordinator,channel,record)
            record["evidence_delta"]=dict(issues=[deepcopy(i) for i in graph.issues if number in (i.get("opened_at"),i.get("closed_at"))],open=[i['id'] for i in graph.pending()],raised=[i['id'] for i in graph.issues if i["opened_at"]==number],closed=[i['id'] for i in graph.issues if i.get('closed_at')==number],
                claims=[dict(id=f["id"],leaves=graph.trace(f["id"]),state=f["state"]) for f in record["artifact"]["findings"]])
        speakers=[v['role'] for v in result['turns']
                  if not v.get("receipt_only")
                  and not v.get("artifact",{}).get("council")
                  and not (v.get("dispatch",{}).get("joint") and v.get("artifact",{}).get("problem_driven"))]
        record['completed_handoffs']=sum(a!=b for a,b in zip(speakers,speakers[1:]))
        record['min_handoffs']=min_handoffs
        handoffs=record['completed_handoffs']
        following=None
        if channel:
            if not at_limit() and hasattr(channel,"wait_for_answers"):
                independent = cooperative and any(
                    t["role"]!=current and not t.get("joint") and not t.get("finalize_approved")
                    and not t.get("feedback_return") for t in coordinator.eligible())
                if independent and hasattr(channel,"question_started"):
                    channel.wait_for_answers(overlap=True)
                else:
                    channel.wait_for_answers()
            live.enqueue(coordinator,channel,channel.take())
        cost=metrics(getattr(model,"calls",[]),0)
        budget_reached=bool(token_limit and cost["input"]+cost["output"]>=token_limit)
        if budget_reached or at_limit():
            if channel:
                with channel.lock:
                    channel.sealed=True
                    live.enqueue(coordinator,channel,channel.take())
            result["status"],coordinator.stop_reason=limit_outcome(
                coordinator.completion_gaps(handoffs),budget_reached)
        else:
            following=coordinator.choose(model)
            if following is None:
                if any(t['status']=='failed' for t in coordinator.tasks.values()):
                    result['status']='needs_revision'
                    coordinator.stop_reason='其他可执行任务已处理，仍有失败任务需要修订'
                else:
                    finish=coordinator.replenish(model,handoffs)
                    following=coordinator.choose(model)
                    if following is None:
                        if finish and not coordinator.completion_gaps(handoffs):result['status']='completed'
                        else:result['status']='insufficient_work' if handoffs<min_handoffs else 'needs_revision'
        if channel and not following and not budget_reached and not at_limit():
            late=channel.take(seal=True)
            if late:
                live.enqueue(coordinator,channel,late)
                following=coordinator.choose(model)
                result["status"]="running"
        record['next_role']=following['role'] if following else ''
        record['task']=following['question'] if following else ''
        record['reason']=following['reason'] if following else ''
        record['next_dispatch']=dict(following) if following else None
        record['metrics']=record_attempt(True,body_end,body_stop)
        publish(record)
        if channel and active.get("event"):live.receipt(coordinator,channel,active,record)
        if on_turn:on_turn(record)
        if not following:break
        active=following
    if coordinator:
        if result['turns'] and result['turns'][-1].get('next_dispatch'):
            last=result['turns'][-1]
            last.update(initial_next_dispatch=last['next_dispatch'],next_dispatch=None,
                        next_role='',task='',reason='')
        result['coordination']=coordinator.export(result['turns'][-1]['completed_handoffs'] if result['turns'] else 0)
        result['recoveries']=result['coordination']['failures']
    result['personal']=personal.save()
    result['calls']=list(getattr(model,'calls',[]))
    if channel:
        with channel.lock:
            channel.sealed=True
            for row in channel.receipts:
                if row['status'] in ('已收到','复核中','已排入复核'):row['status']='未完成'
            result.update(channel.view())
    result["report"]=assemble(dict(result,turns=carried+result["turns"]))
    if graph and getattr(graph,'quality',False):
        from .goal_loop import annotate
        annotate(result)
        if cooperative:
            from .cooperation import summarize
            summarize(result)
        from .revisions import audit
        audit(result)
    if channel:
        from .report_versions import project
        project(result)
    if role or cooperative:
        from .delivery_b import compose
        try:
            compose(model,result,carried+result["turns"])
        except (KeyError,TypeError,ValueError,AttributeError,IndexError) as exc:
            result["report"]["writing_error"]=type(exc).__name__
        result["calls"]=list(getattr(model,"calls",[]))
    result['metrics']=metrics(result['calls'],perf_counter()-started)
    return result
