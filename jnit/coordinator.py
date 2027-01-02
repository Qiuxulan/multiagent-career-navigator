"""Evidence-referenced pending work and dynamic selection; no fixed role cycle."""
import hashlib
from copy import deepcopy

from .dispatch_rules import SCENARIOS,TRIGGERS,scenario_catalog,PROPOSAL_FORMAT
from .context_budget import artifact_summaries, task_summary, take, workflow_ask
from .team import ensure_work, STAGED


class Coordinator:
    def __init__(self,goal,min_handoffs=0):
        self.goal=goal;self.min_handoffs=min_handoffs
        self.tasks={};self.artifacts=[];self.decisions=[];self.rejected=[]
        self.refs={'USER_GOAL'};self.ref_owner={'USER_GOAL':'用户'};self.seen=set();self.stop_reason=''
        self.context={}
        self.failures=[]
        self.managed=False
        self.scoped=False
        self.rechecking=False
        self.suggestions={}
        self.protocol_repairs=[]
        self.request_issues=[]

    def opening(self,role):
        intent={'个人分析':'profile_overview','职业匹配':'check_requirements',
                '行业分析':'verify_premise','学习规划':'compare_paths'}[role]
        return self.add(dict(intent=intent,question=self.goal,reason='用户发起综合任务',
                             trigger='initial_question',basis_refs=['USER_GOAL']),origin='用户')

    def normalize_request(self,proposal,origin):
        if not isinstance(proposal,dict):return proposal
        value=dict(proposal);changes=[]
        if (isinstance(value.get("action"),str) and value["action"] in SCENARIOS
                and (not value.get("intent") or value["intent"]==SCENARIOS[value["action"]][0])):
            value["intent"]=value["action"];changes.append("intent")
        for target,aliases in {"question":("details",),"reason":("why",)}.items():
            if not isinstance(value.get(target),str) or not value[target].strip():
                candidate=next((value[k] for k in aliases if isinstance(value.get(k),str) and value[k].strip()),None)
                if candidate:value[target]=candidate;changes.append(target)
        if (not isinstance(value.get("question"),str) or not value["question"].strip()) and isinstance(value.get("reason"),str) and value["reason"].strip() and isinstance(value.get("intent"),str) and value["intent"] in SCENARIOS:
            value["question"]=value["reason"];changes.append("question_from_reason")
        if not value.get("basis_refs") and isinstance(value.get("evidence_refs"),list):
            value["basis_refs"]=value["evidence_refs"];changes.append("basis_refs")
        if not isinstance(value.get("trigger","new_finding"),str) or value.get("trigger","new_finding") not in TRIGGERS:
            value["trigger_note"]=str(value.get("trigger",""))[:200]
            value["trigger"]="new_finding";changes.append("trigger")
        if not value.get("basis_refs") and origin.split()[0] in self.refs:
            value["basis_refs"]=[origin.split()[0]];changes.append("basis_refs")
        if changes:self.protocol_repairs.append(dict(origin=origin,fields=changes,original=deepcopy(proposal),normalized=deepcopy(value)))
        return value

    def add(self,proposal,origin):
        proposal=self.normalize_request(proposal,origin)
        def reject(reason):
            self.rejected.append(dict(origin=origin,proposal=deepcopy(proposal),reason=reason))
            if origin.startswith("A") and reason in ('动作未定义','缺少具体问题或影响说明','派单依据缺失或无法定位','前置任务不存在','触发类型未定义'):
                issue=dict(id="R"+str(len(self.request_issues)+1),origin=origin,proposal=deepcopy(proposal),reason=reason,status="open")
                self.request_issues.append(issue)
                source=next((a for a in self.artifacts if a["id"]==origin.split()[0]),None)
                if source is not None:source.setdefault("request_issues",[]).append(issue)
            return None
        if not isinstance(proposal,dict):return reject('派单不是对象')
        intent=proposal.get('intent');question=proposal.get('question');reason=proposal.get('reason')
        if not isinstance(intent,str) or intent not in SCENARIOS:return reject('动作未定义')
        if not isinstance(question,str) or not question.strip() or not isinstance(reason,str) or not reason.strip():
            return reject('缺少具体问题或影响说明')
        trigger=proposal.get('trigger','new_finding')
        if not isinstance(trigger,str) or trigger not in TRIGGERS:return reject('触发类型未定义')
        if self.managed and origin.startswith("A"):
            if intent in STAGED:
                self.suggestions[intent]=question.strip()[:320]
                return None
            same=[t for t in self.tasks.values() if t["intent"]==intent]
            if same and trigger not in ("condition_changed","evidence_conflict"):
                return reject("同类工作已登记，保留最新发现交给审查")
            if (intent in ("verify_skill","revise_profile") and
                any(t["intent"] in ("verify_skill","revise_profile") for t in self.tasks.values())):
                return reject("个人复核已安排，未决项交由实操诊断")
            if SCENARIOS[intent][0] in ("职业匹配","行业分析") and any(
                    t['role']==SCENARIOS[intent][0] for t in self.tasks.values()) and trigger not in ("evidence_conflict","condition_changed"):
                return reject("已有该角色的岗位或行业调研，新增意见纳入后续复核")
            if len(same)>=2:return reject("该项已补查，保留局限")
        if origin=="产出核查" and intent in self.suggestions:
            question+=" 补充关注："+self.suggestions.pop(intent)
        basis=proposal.get('basis_refs',[])
        if isinstance(basis,list) and all(isinstance(r,str) for r in basis):
            basis=[self.tasks.get(r,{}).get("artifact_id",r) for r in basis]
        if not isinstance(basis,list) or not basis or any(not isinstance(r,str) or r not in self.refs for r in basis):
            return reject('派单依据缺失或无法定位')
        deps=proposal.get('depends_on',[])
        if isinstance(deps,list) and all(isinstance(d,str) for d in deps):
            deps=[next((t["id"] for t in reversed(list(self.tasks.values())) if t["intent"]==d),d) for d in deps]
        if not isinstance(deps,list) or any(not isinstance(d,str) or d not in self.tasks for d in deps):
            return reject('前置任务不存在')
        # New evidence allows a real revisit. Repeating the same work on the same basis does not.
        fingerprint=(intent,' '.join(question.casefold().split()),tuple(sorted(basis)))
        limits = None
        if SCENARIOS[intent][0] in ("职业匹配","行业分析"):
            keys = ("source_type","required_fields","allowed_hosts")
            limits = proposal.get("search_constraints",{k:proposal[k] for k in keys if k in proposal})
            if not isinstance(limits,dict) or set(limits)-set(keys):
                return reject("无效的检索范围")
            if limits:
                from .site_search import domains, RULES
                from .search_constraints import restrictions
                try:
                    restrictions(SCENARIOS[intent][0],question,{"search_constraints":limits},[],RULES["groups"],domains)
                except ValueError:
                    return reject("无效的来源或证据字段")
                fingerprint += (tuple((k,repr(limits[k])) for k in sorted(limits)),)
        if fingerprint in self.seen:return reject('同一依据下的重复任务')
        ident='D'+hashlib.sha256(repr(fingerprint).encode()).hexdigest()[:12]
        task=dict(id=ident,role=SCENARIOS[intent][0],intent=intent,question=question.strip()[:1600],
                  reason=reason.strip()[:800],trigger=trigger,basis_refs=basis,depends_on=deps,
                  expected_output=SCENARIOS[intent][3],priority=TRIGGERS[trigger],status='pending',origin=origin)
        if limits:task['search_constraints']=deepcopy(limits)
        self.tasks[ident]=task;self.seen.add(fingerprint)
        return task

    def view(self):
        return dict(user_goal=self.goal,planning_context=self.context,
                    artifacts=deepcopy(self.artifacts),tasks=deepcopy(list(self.tasks.values())))

    def ingest(self,task,reply,number):
        artifact=deepcopy(reply.artifact) if isinstance(reply.artifact,dict) else {}
        if not artifact:
            artifact=dict(status='partial',findings=[],unresolved=['角色未提交结构化产物，只有文字回答'])
        if artifact.get('status') not in ('done','partial','blocked'):artifact['status']='partial'
        ident='A'+str(number)
        artifact.update(id=ident,role=task['role'],task_id=task['id'],intent=task['intent'])
        self.refs.add(ident);self.ref_owner[ident]=task['role']
        personal=reply.personal or {}
        if task['role']=='个人分析':
            for revision in personal.get('trace',{}).get('revisions',[]):
                old,new=revision['old'],revision['new']
                retired={old}
                for prior in self.artifacts:
                    for finding in prior['findings']:
                        if retired.intersection(finding['evidence_refs']):
                            finding.update(state='superseded',replaced_by=new)
                            retired.add(finding['id'])
                self.refs.difference_update(retired)
                for pending in self.tasks.values():
                    if pending['status']=='pending' and retired.intersection(pending['basis_refs']):
                        pending['basis_refs']=list(dict.fromkeys(new if r in retired else r for r in pending['basis_refs']))
        for claim in personal.get('claims',[]):
            if claim.get('id'):
                self.refs.add(claim['id']);self.ref_owner[claim['id']]='个人分析'
        for source in personal.get('sources',[]):
            if source.get('id'):
                self.refs.add(source['id']);self.ref_owner[source['id']]='个人分析'
        for source in artifact.get('sources',[]):
            if isinstance(source,dict) and source.get('id'):
                self.refs.add(source['id']);self.ref_owner[source['id']]=task['role']
        findings=artifact.get('findings',[])
        if not isinstance(findings,list):findings=[]
        checked=[]
        for i,finding in enumerate(findings,1):
            if not isinstance(finding,dict) or not isinstance(finding.get('statement'),str):continue
            item=dict(finding,id=ident+'F'+str(i))
            refs=item.get('evidence_refs',[])
            if not isinstance(refs,list):refs=[]
            item['evidence_refs']=[r for r in refs if isinstance(r,str) and r in self.refs]
            if item.get('state') not in ('supported','assumed','tentative'):item['state']='tentative'
            if not item['evidence_refs']:item['state']='tentative'
            self.refs.add(item['id']);self.ref_owner[item['id']]=task['role'];checked.append(item)
        artifact['findings']=checked
        if not checked and artifact['status']=='done':artifact['status']='partial'
        task['status']='done' if artifact['status']=='done' else artifact['status']
        if task.get('failure_count'):
            for event in self.failures:
                if event['task_id']==task['id']:
                    event.update(outcome='recovered', recovered_turn=number, artifact_status=task['status'])
        task['artifact_id']=ident
        self.artifacts.append(artifact)
        if isinstance(artifact.get('planning_context'),dict):
            if number==1 and task['role']=='个人分析':
                self.managed=True
            allowed_context={'directions','location','career_stage','horizon','weekly_hours','hard_constraints','soft_preferences','priorities'}
            self.context.update({k:v for k,v in artifact['planning_context'].items()
                                 if k in allowed_context and v not in (None, '', [], {})})
        resolved=artifact.get('resolves',[])
        if artifact['status']=='done' and isinstance(resolved,list):
            for old_id in resolved:
                old=self.tasks.get(old_id) if isinstance(old_id,str) else None
                if old and old.get('artifact_id') in task['basis_refs'] and old['status'] in ('partial','blocked'):
                    old.update(status='resolved',resolved_by=task['id'])
        proposals=reply.dispatch_proposals if isinstance(reply.dispatch_proposals,list) else []
        for proposal in proposals[:4]:self.add(proposal,origin=ident)
        if not proposals and reply.next_role and not self.managed:
            # Backward compatibility is explicit in the trace, not the primary selection rule.
            import re
            has_plan = any(a.get('learning', {}).get('routes') for a in self.artifacts)
            learning_action = ('compare_paths' if (not has_plan and re.search('比较|先修|投入|成本|评估', reply.task or ''))
                               else ('revise_path' if has_plan else 'draft_path'))
            action={'个人分析':'verify_skill','职业匹配':'revise_candidates',
                    '行业分析':'verify_premise','学习规划':learning_action}.get(reply.next_role)
            if action and reply.task and reply.reason:
                self.add(dict(intent=action,question=reply.task,reason=reply.reason,trigger='new_finding',basis_refs=[ident]),origin=ident+' legacy_handoff')
        return artifact

    def record_failure(self, task, error, *, retry=True):
        """Defer once. A failed call is neither a handoff nor an artifact."""
        task['failure_count'] = task.get('failure_count', 0) + 1
        retry = retry and task['failure_count'] == 1
        task['status'] = 'retry_wait' if retry else 'failed'
        task['failed_after_turn'] = len(self.artifacts)
        failed_roles=getattr(error,"failed_roles",[])
        event = dict(task_id=task['id'], role="、".join(failed_roles) if failed_roles else task.get("executor",task['role']), intent=task['intent'],
                     executor=getattr(error,"executor",task.get("executor",task["role"])),failed_roles=failed_roles,
                     after_turn=len(self.artifacts), reason=str(error)[:240],
                     outcome='deferred' if retry else 'failed')
        if not retry:
            for old in self.failures:
                if old['task_id']==task['id']:
                    old['outcome']='failed'
        self.failures.append(event)
        return event

    def eligible(self):
        result=[]
        for task in self.tasks.values():
            if task['status']!='pending':continue
            # A bounded peer lookup gates the reply until it returns. With
            # partial coverage the speaker can still explain the evidence gap.
            deps = (self.tasks[d] for d in task['depends_on'])
            if all(dep['status'] in ('done','resolved') or
                   (task.get('op')=='exchange' and dep.get('peer_probe') and dep['status']=='partial')
                   for dep in deps):
                result.append(task)
        return result

    def choose(self,model):
        from .live import priority_task
        forced=priority_task(self)
        if forced:return forced
        if not self.scoped:ensure_work(self)
        candidates=self.eligible()
        waiting = [t for t in self.tasks.values() if t['status']=='retry_wait']
        ready = [t for t in waiting if t['failed_after_turn'] < len(self.artifacts)]
        recovering = bool(ready or (waiting and not candidates))
        if recovering:
            candidates = (ready or waiting)[:1]
        elif waiting:
            tried = {t['role'] for t in waiting}
            candidates = [t for t in candidates if t['role'] not in tried] or candidates
        if not candidates:return None
        if self.managed:
            missing=[t for t in candidates if not any(a['role']==t['role'] for a in self.artifacts)]
            if missing:candidates=missing
        priority=min(t['priority'] for t in candidates)
        candidates=[t for t in candidates if t['priority']==priority]
        index=0;reason='规则优先级；同级按任务进入队列的顺序';method='rule'
        if recovering:
            reason='前次未产出可用结果，保留原任务和依据，限一次恢复执行'
            method='recovery'
        if len(candidates)>1:
            try:
                data={'用户目标':self.goal,'补充条件':self.context.get("用户确认的补充",""),'当前产物':artifact_summaries(self.artifacts,2200),
                      '候选':take((task_summary(t) for t in candidates),4400)}
                if not data['候选']:
                    raise ValueError('没有可压缩的候选')
                short=dict(data, 当前产物=artifact_summaries(self.artifacts,750))
                value=workflow_ask(model,'dispatch.choose',
                    '只从候选任务中选择下一项。优先处理会改变方向、约束或有效判断的问题，避免重复工作，不能按固定角色轮询。'
                    '只返回 JSON {"index":0,"reason":"具体选择原因"}。不得创造候选外任务。',
                    data,short)
                if type(value.get('index')) is int and 0<=value['index']<len(data['候选']):
                    selected=data['候选'][value['index']]['id']
                    index=next(i for i,t in enumerate(candidates) if t['id']==selected)
                    reason=str(value.get('reason',''))[:800];method='model_within_priority'
            except (RuntimeError,ValueError,KeyError,TypeError,AttributeError):
                reason='同级排序调用失败，使用规则与队列顺序'
        chosen=candidates[index];chosen['status']='running'
        self.decisions.append(dict(candidates=[t['id'] for t in candidates],selected=chosen['id'],
                                   role=chosen['role'],question=chosen['question'],basis_refs=chosen['basis_refs'],
                                   trigger=chosen['trigger'],priority=priority,method=method,reason=reason))
        return chosen

    def completion_gaps(self,handoffs):
        gaps=[]
        if handoffs<self.min_handoffs:gaps.append(f'完成 {handoffs} 次转交，目标至少 {self.min_handoffs} 次')
        feedback=[t for t in self.tasks.values() if t.get("event")]
        if any(t["status"] not in ("done","replaced") for t in feedback):
            gaps.append("用户补充仍有待核实的处理步骤")
        if self.scoped:
            if not feedback:gaps.append("还没有处理本次追问")
            return gaps
        complete_roles={a['role'] for a in self.artifacts if a['status']=='done'}
        for role in ('个人分析','职业匹配','行业分析','学习规划'):
            if role not in complete_roles:gaps.append(role+'尚未交付完成的本职产物')
        core=[a for a in self.artifacts if not a.get("event")]
        if not core or core[-1]['intent'] not in ('finalize_recommendation','finalize_plan') or core[-1]['status']!='done':
            gaps.append('尚无经过前序处理的最终共同产物')
        reviews={'audit_fit','audit_recommendation','audit_plan'}
        changes=[i for i,a in enumerate(self.artifacts) if a['intent'] in ('revise_profile','revise_candidates','revise_path') or
                 (a['role']=='个人分析' and a.get('changes')) or (self.tasks[a['task_id']]['trigger']=='condition_changed' and not a.get('event'))]
        last_change=max(changes,default=-1)
        if not any(i>=last_change and a['status']=='done' and a['intent'] in reviews for i,a in enumerate(self.artifacts)):gaps.append('尚无覆盖最新修订的完成方案复核')
        cross_used=any(any(self.ref_owner.get(ref) in ('个人分析','职业匹配','行业分析','学习规划') and self.ref_owner[ref]!=task['role'] for ref in task['basis_refs']) for task in self.tasks.values() if task['status'] in ('done','resolved'))
        if not cross_used:gaps.append('尚无实际使用其他角色产物的完成任务')
        if any(t['status']=='pending' for t in self.tasks.values()):gaps.append('仍有未执行任务')
        if any(t['status'] in ('retry_wait','failed') for t in self.tasks.values()):gaps.append('存在执行失败或待恢复的任务')
        if any(t['status']=='partial' and (next((a.get('unresolved') for a in self.artifacts if a.get('task_id')==t['id']),None)) for t in self.tasks.values()):gaps.append('存在尚未处理的任务缺口')
        if any(t['status']=='blocked' for t in self.tasks.values()):gaps.append('存在未解除的阻塞任务')
        return gaps

    def replenish(self,model,handoffs):
        gaps=self.completion_gaps(handoffs)
        if self.scoped:
            self.stop_reason="本次追问已处理，沿用未受影响的成果" if not gaps else "追问仍有未完成的工作"
            return not gaps
        if self.managed and not gaps:
            self.stop_reason="交付与审查已完成，所有必要任务均已处理"
            return True
        if self.managed and any(a['intent']=='finalize_plan' for a in self.artifacts):
            self.stop_reason="计划已交付，仍需核对未完成事项"
            return False
        try:
            state=dict(planning_context=self.context,artifacts=artifact_summaries(self.artifacts,4300),
                       tasks=take((task_summary(t) for t in reversed(list(self.tasks.values()))),3200))
            data={'目标':self.goal,'状态':state,'允许动作':scenario_catalog(),
                  '可引用ID':take(sorted(self.refs),2400),'程序检查仍缺少':gaps,'已执行转交次数':handoffs}
            smaller=dict(data,状态=dict(state,artifacts=artifact_summaries(self.artifacts,1600),tasks=state['tasks'][:3]))
            value=workflow_ask(model,'dispatch.replenish','你是职业规划讨论的调度规划器。根据用户目标和真实产物找出尚未解决、值得执行的工作。'
                '没有待办时才调用你，不按角色固定排队。学习规划可以在最终选择前比较投入。'
                '每个新任务必须说明触发依据、要核查什么、会改变什么。不能为凑次数改写同一问题重复派单。'
                '若暂定判断影响最终推荐，安排复核或明确降为不采用；普通不确定性可以保留。'
                '先处理必要核查，再考虑最终汇总。有 finalization 草案时仍可提出有依据的返工。'
                '只返回 JSON {"dispatch_proposals":[],"ready_to_finish":false,"stop_reason":"原因","remaining_issues":[]}。'
                +PROPOSAL_FORMAT,data,smaller)
        except (RuntimeError,ValueError,KeyError,TypeError,AttributeError) as error:
            self.stop_reason='调度规划未完成：'+type(error).__name__;return False
        proposals=value.get('dispatch_proposals',[]) if isinstance(value,dict) else []
        if isinstance(proposals,list):
            for proposal in proposals[:6]:self.add(proposal,origin='coordinator')
        pending=self.eligible()
        if pending:return True
        ready=isinstance(value,dict) and value.get('ready_to_finish') is True
        self.stop_reason=str(value.get('stop_reason','没有提出可执行的新任务'))[:1000] if isinstance(value,dict) else '调度返回格式错误'
        self.decisions.append(dict(method='stop_check',ready_requested=ready,unmet=gaps,reason=self.stop_reason))
        if isinstance(value,dict) and value.get('remaining_issues'):
            self.stop_reason += '；仍有具体问题未处理'
            return False
        return ready and not gaps

    def export(self,handoffs):
        return dict(tasks=deepcopy(list(self.tasks.values())),artifacts=deepcopy(self.artifacts),
                    failures=deepcopy(self.failures),protocol_repairs=deepcopy(self.protocol_repairs),
                    decisions=deepcopy(self.decisions),rejected=deepcopy(self.rejected),
                    completed_handoffs=handoffs,min_handoffs=self.min_handoffs,
                    completion_gaps=self.completion_gaps(handoffs),stop_reason=self.stop_reason)
