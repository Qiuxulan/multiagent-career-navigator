"""Evidence-referenced pending work and dynamic selection; no fixed role cycle."""
import hashlib
from copy import deepcopy

from .dispatch_rules import SCENARIOS,TRIGGERS,scenario_catalog,PROPOSAL_FORMAT


class Coordinator:
    def __init__(self,goal,min_handoffs=10):
        self.goal=goal;self.min_handoffs=min_handoffs
        self.tasks={};self.artifacts=[];self.decisions=[];self.rejected=[]
        self.refs={'USER_GOAL'};self.ref_owner={'USER_GOAL':'用户'};self.seen=set();self.stop_reason=''
        self.context={}

    def opening(self,role):
        intent={'个人分析':'profile_overview','职业匹配':'check_requirements',
                '行业分析':'verify_premise','学习规划':'compare_paths'}[role]
        return self.add(dict(intent=intent,question=self.goal,reason='用户发起综合任务',
                             trigger='initial_question',basis_refs=['USER_GOAL']),origin='用户')

    def add(self,proposal,origin):
        def reject(reason):
            self.rejected.append(dict(origin=origin,proposal=deepcopy(proposal),reason=reason))
            return None
        if not isinstance(proposal,dict):return reject('派单不是对象')
        intent=proposal.get('intent');question=proposal.get('question');reason=proposal.get('reason')
        if not isinstance(intent,str) or intent not in SCENARIOS:return reject('动作未定义')
        if not isinstance(question,str) or not question.strip() or not isinstance(reason,str) or not reason.strip():
            return reject('缺少具体问题或影响说明')
        trigger=proposal.get('trigger','new_finding')
        if not isinstance(trigger,str) or trigger not in TRIGGERS:return reject('触发类型未定义')
        basis=proposal.get('basis_refs',[])
        if not isinstance(basis,list) or not basis or any(not isinstance(r,str) or r not in self.refs for r in basis):
            return reject('派单依据缺失或无法定位')
        deps=proposal.get('depends_on',[])
        if not isinstance(deps,list) or any(not isinstance(d,str) or d not in self.tasks for d in deps):
            return reject('前置任务不存在')
        # New evidence allows a real revisit. Repeating the same work on the same basis does not.
        fingerprint=(intent,' '.join(question.casefold().split()),tuple(sorted(basis)))
        if fingerprint in self.seen:return reject('同一依据下的重复任务')
        ident='D'+hashlib.sha256(repr(fingerprint).encode()).hexdigest()[:12]
        task=dict(id=ident,role=SCENARIOS[intent][0],intent=intent,question=question.strip()[:1600],
                  reason=reason.strip()[:800],trigger=trigger,basis_refs=basis,depends_on=deps,
                  expected_output=SCENARIOS[intent][3],priority=TRIGGERS[trigger],status='pending',origin=origin)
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
        for i,finding in enumerate(findings[:12],1):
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
        task['artifact_id']=ident
        self.artifacts.append(artifact)
        if isinstance(artifact.get('planning_context'),dict):
            allowed_context={'directions','location','career_stage','horizon','weekly_hours','hard_constraints','soft_preferences','priorities'}
            self.context.update({k:v for k,v in artifact['planning_context'].items() if k in allowed_context})
        resolved=artifact.get('resolves',[])
        if artifact['status']=='done' and isinstance(resolved,list):
            for old_id in resolved:
                old=self.tasks.get(old_id) if isinstance(old_id,str) else None
                if old and old.get('artifact_id') in task['basis_refs'] and old['status'] in ('partial','blocked'):
                    old.update(status='resolved',resolved_by=task['id'])
        proposals=reply.dispatch_proposals if isinstance(reply.dispatch_proposals,list) else []
        for proposal in proposals[:4]:self.add(proposal,origin=ident)
        if not proposals and reply.next_role:
            # Backward compatibility is explicit in the trace, not the primary selection rule.
            action={'个人分析':'verify_skill','职业匹配':'revise_candidates',
                    '行业分析':'verify_premise','学习规划':'revise_path'}.get(reply.next_role)
            if action and reply.task and reply.reason:
                self.add(dict(intent=action,question=reply.task,reason=reply.reason,trigger='new_finding',basis_refs=[ident]),origin=ident+' legacy_handoff')
        return artifact

    def eligible(self):
        result=[]
        for task in self.tasks.values():
            if task['status']!='pending':continue
            if all(self.tasks[d]['status'] in ('done','resolved') for d in task['depends_on']):result.append(task)
        return result

    def choose(self,model):
        candidates=self.eligible()
        if not candidates:return None
        priority=min(t['priority'] for t in candidates)
        candidates=[t for t in candidates if t['priority']==priority]
        index=0;reason='规则优先级；同级按任务进入队列的顺序';method='rule'
        if len(candidates)>1:
            try:
                value=model.ask('只从候选任务中选择下一项。优先处理会改变方向、约束或有效判断的问题，避免重复工作，不能按固定角色轮询。'
                    '只返回 JSON {"index":0,"reason":"具体选择原因"}。不得创造候选外任务。',
                    {'用户目标':self.goal,'当前产物':self.artifacts[-8:],'候选':candidates})
                if type(value.get('index')) is int and 0<=value['index']<len(candidates):
                    index=value['index'];reason=str(value.get('reason',''))[:800];method='model_within_priority'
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
        complete_roles={a['role'] for a in self.artifacts if a['status']=='done'}
        for role in ('个人分析','职业匹配','行业分析','学习规划'):
            if role not in complete_roles:gaps.append(role+'尚未交付完成的本职产物')
        if not self.artifacts or self.artifacts[-1]['intent'] not in ('finalize_recommendation','finalize_plan') or self.artifacts[-1]['status']!='done':
            gaps.append('尚无经过前序处理的最终共同产物')
        reviews={'audit_fit','audit_recommendation','audit_plan'}
        changes=[i for i,a in enumerate(self.artifacts) if a['intent'] in ('revise_profile','revise_candidates','revise_path') or self.tasks[a['task_id']]['trigger']=='condition_changed']
        last_change=max(changes,default=-1)
        if not any(i>=last_change and a['status']=='done' and a['intent'] in reviews for i,a in enumerate(self.artifacts)):gaps.append('尚无覆盖最新修订的完成方案复核')
        cross_used=any(any(self.ref_owner.get(ref) in ('个人分析','职业匹配','行业分析','学习规划') and self.ref_owner[ref]!=task['role'] for ref in task['basis_refs']) for task in self.tasks.values() if task['status'] in ('done','resolved'))
        if not cross_used:gaps.append('尚无实际使用其他角色产物的完成任务')
        if any(t['status']=='pending' for t in self.tasks.values()):gaps.append('仍有未执行任务')
        if any(t['status']=='partial' and (next((a.get('unresolved') for a in self.artifacts if a.get('task_id')==t['id']),None)) for t in self.tasks.values()):gaps.append('存在尚未处理的任务缺口')
        if any(t['status']=='blocked' for t in self.tasks.values()):gaps.append('存在未解除的阻塞任务')
        return gaps

    def replenish(self,model,handoffs):
        gaps=self.completion_gaps(handoffs)
        try:
            value=model.ask('你是职业规划讨论的调度规划器。根据用户目标和真实产物找出尚未解决、值得执行的工作。'
                '没有待办时才调用你，不按角色固定排队。学习规划可以在最终选择前比较投入。'
                '每个新任务必须说明触发依据、要核查什么、会改变什么。不能为凑次数改写同一问题重复派单。'
                '若暂定判断影响最终推荐，安排复核或明确降为不采用；普通不确定性可以保留。'
                '先处理必要核查，再考虑最终汇总。有 finalization 草案时仍可提出有依据的返工。'
                '只返回 JSON {"dispatch_proposals":[],"ready_to_finish":false,"stop_reason":"原因","remaining_issues":[]}。'
                +PROPOSAL_FORMAT,
                {'目标':self.goal,'状态':self.view(),'允许动作':scenario_catalog(),
                 '可引用ID':sorted(self.refs),'程序检查仍缺少':gaps,'已执行转交次数':handoffs})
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
                    decisions=deepcopy(self.decisions),rejected=deepcopy(self.rejected),
                    completed_handoffs=handoffs,min_handoffs=self.min_handoffs,
                    completion_gaps=self.completion_gaps(handoffs),stop_reason=self.stop_reason)
