"""Event-driven collaboration over existing roles and the verifiable artifact graph.

Only work that can change a deliverable is scheduled. The fixed comparator uses
the same actions, evidence, permissions and stop conditions, with cyclic slots.
"""
from copy import deepcopy
import re

from .agenda import Agenda, P, J, I, L, JOBS, INDUSTRY, ORDER
from .coordinator import Coordinator
from .dispatch_rules import SCENARIOS
from .publication import FINAL, BLOCKED
from .goal_loop import current
from .capabilities import live
from .context_budget import workflow_ask, task_summary
from .deliverables import clean

OPEN = {"running","pending","retry_wait"}
INFORMATION = {"feedback_respond","feedback_confirm","feedback_boundary"}


def owner_for(goal, default):
    # An explicit address takes precedence; otherwise use the requested work.
    if default != P:
        return default
    if re.search("行业|商业落地|行业前景|发展趋势|哪些企业在",goal[:45]):
        return I
    if re.search("岗位要求|职位描述|招聘条件|岗位原文|岗位对比",goal[:45]):
        return J
    return default


def time_dependent(a, f):
    return (a["role"] == L and (f.get("product") == "L03" or a["intent"]=="feedback_confirm")
            or a["intent"] in FINAL and (f["id"].endswith("Fcost") or f.get("dimension")=="budget"))


def restore_pending(c, box, tasks):
    """Rebind receipt/issue ids only to runnable tasks. A missing id must never suppress a check."""
    records={e["id"]:e for e in box.receipts}
    for old in tasks or []:
        if old["status"] not in OPEN or old.get("issue") or old.get("peer_repair"):
            continue
        t=deepcopy(old)
        if t.get("event") and t["event"] not in records:
            continue
        if t.get("event"):
            records[t["event"]]["status"]="已排入复核"
        c.tasks[t["id"]]=dict(t,status="pending",restored=True)
    for t in c.tasks.values():
        t["depends_on"]=[k for k in t["depends_on"] if k in c.tasks]
    for q in c.graph.pending():
        q.pop("task",None)
        target=c.graph.nodes.get(q["target"],{})
        if target.get("state") in ("superseded","withdrawn") or q["action"]=="重审建议":
            q.update(status="superseded",decision="旧版已停用",closed_at=c.graph.turn)
            if q["action"]=="重审建议":
                c.dirty.add("prior_review")
    from .revisions import effective
    c.active_scopes=effective(box.receipts)
    c.scoped_only=bool(current(c)[1]) and not c.tasks and not c.graph.pending()


class Collaboration(Agenda):
    cooperative=True

    def __init__(self,goal,mode="dynamic"):
        super().__init__(goal,0,"quality")
        self.mode=mode
        self.graph.cooperative=True
        self.dirty=set()
        self.scoped_only=False
        self.group_no=0
        self.previous=None
        self.previous_event=None

    def view(self):
        data=super().view()
        data["decision_refs"]=[k for k in self.graph.nodes if live(self.graph,k)]
        return data

    def opening(self,role):
        return super().opening(owner_for(self.goal,role) if self.mode=="dynamic" else P)

    def add(self,proposal,origin):
        if not origin.startswith("A"):
            return super().add(proposal,origin)
        if not isinstance(proposal,dict):
            return None
        action=proposal.get("intent")
        info=SCENARIOS.get(action) if isinstance(action,str) else None
        if not info or not proposal.get("reason") or not proposal.get("question"):
            self.rejected.append(dict(origin=origin,reason="协作请求没有可执行的问题"))
            return
        # No routine audits or second complete reports. Finalization is a readiness check.
        source=next((a for a in self.artifacts if a["id"]==origin),{})
        if source.get("role")==info[0] and proposal.get("trigger")!="evidence_conflict":
            self.proposals.append(dict(origin=origin,proposal=proposal,status="合并",reason="当前角色已办理，等待新的外部依据"))
            return
        if action in FINAL or action.startswith("audit_") or info[0]==L:
            self.proposals.append(dict(origin=origin,proposal=proposal,status="产物需求",reason="按交付依赖合并"))
            return
        return super().add(proposal,origin)

    def ingest(self,task,reply,number):
        a=super().ingest(task,reply,number)
        a["cooperative"]=True
        from .council import visible_voice
        a["speaker_text"]=visible_voice(self,a)[:360]
        if a.get("forum"):
            from .discourse import respond_next
            if any(f.get("quarantined") for f in a["findings"]):
                a["forum"].update(fresh=False,pick=None)
                a["speaker_text"]="这项判断还缺少个人分工依据，先按项目成果处理。"
            else:a["speaker_text"]=a["message"]
            respond_next(self,task,a)
        if task.get("kind")=="direction" and task.get("op")=="compare_roles":a["new_direction"]=True
        if a.get("council"):
            a["speaker"]="四方合议"
            a["contributors"]=a["council"]["contributors"]
            if a.get("findings") and len(a["contributors"])<4:
                a["speaker_text"]="本轮先保留阶段性建议，还缺"+"、".join(r for r in ORDER if r not in a["contributors"])+"的有效依据。"
        if a["intent"]=="feedback_respond":
            # Never present unsupported material as a live personal claim.
            if not any(live(self.graph,f["id"]) for f in a["findings"]) and any(f.get("quarantined") for f in a["findings"]):
                a["speaker_text"]="涉及个人分工的部分还需你的确认。"
        if a["intent"]=="feedback_revise_profile":
            declaration=next((f for f in a["findings"] if f.get("provenance")=="用户自述"),None)
            if declaration:
                a["speaker_text"]="按你补充的分工，面试时可以讲自己负责的部分。"+("建议先讲评估口径、基线和误差分析，模型调优指标单列为项目结果。" if "评估" in declaration["quote"] else "项目最终指标单列为团队结果。")
        if task.get("issue"):
            a["speaker_text"]=" ".join(f["statement"] for f in a["findings"] if live(self.graph,f["id"]))[:220]
            if not a["speaker_text"]:
                confirmed=next((f["statement"] for earlier in reversed(self.artifacts[:-1]) if earlier["role"]==a["role"]
                    for f in earlier["findings"] if f.get("state")=="supported" and live(self.graph,f["id"])),None)
                a["speaker_text"]=("对照原文后，可以用来判断的是这点。"+confirmed[:170]) if confirmed else "我把缺少原文支持的部分从建议里撤下了。"
            for q in self.graph.issues:
                if q.get("closed_at")==number and q.get("decision")=="修订":
                    old=self.graph.nodes[q["target"]]
                    new=self.graph.nodes.get(q.get("result"),{})
                    if new.get("statement")==old.get("statement") and not new.get("quote"):
                        q.update(status="withheld",decision="无新依据")
                        new.update(held=True)
        if a.get("forum",{}).get("topic")=="discussion" and a["forum"].get("fresh") and current(self)[1]:
            prior=current(self)[1].get("council",{})
            pick=a["forum"].get("pick")
            if type(pick)==int and pick in range(len(prior.get("options",[]))) and prior["options"][pick]!=prior.get("chosen") and a["forum"].get("refs"):
                self.dirty.add(a["id"])
        if a["intent"] in FINAL:
            self.dirty.clear()
            a["delivery_type"]=reply.artifact.get("delivery_type","conditional")
        elif not a.get("branch") and a["intent"] not in INFORMATION and current(self)[1]:
            self.dirty.add(a["id"])
        # Only surface an actual cross-role dispatch. Do not generate fake exchanges.
        sender=next((p["role"] for p in self.artifacts if p["id"]==task.get("origin")),None)
        if not a.get("forum") and sender and sender!=a["role"] and not a.get("council") and not task.get("issue"):
            a["speaker_text"]="接着"+sender+"刚才的问题，"+a["speaker_text"]
        request=next((p["proposal"] for p in self.proposals if p.get("origin")==a["id"] and p["status"]=="入队"
                      and SCENARIOS.get(p["proposal"].get("intent"),[a["role"]])[0]!=a["role"]),None)
        if request and not task.get("event") and not task.get("issue"):
            a["speaker_text"]+=" @"+SCENARIOS[request["intent"]][0]+" "+request["question"][:112]
        self.observe_conflicts()
        # Receipts carry no independent position. Only substantive exchanges advance the counter.
        receipt=a["intent"] in ("feedback_confirm","feedback_boundary") and not task.get("addressed")
        a["receipt_only"]=receipt
        if not receipt:
            voice=a.get("speaker",a["role"])
            if voice!=self.previous or (task.get("event") and task["event"]!=self.previous_event):
                self.group_no+=1
            self.previous=voice
            self.previous_event=task.get("event")
        a["discussion_turn"]=self.group_no
        return a

    def align(self,a):
        plan,_=current(self)
        if not plan or not a["findings"] or not live(self.graph,a["findings"][0]["id"]):
            return
        pick=a.get("route_pick")
        if type(pick)!=int or pick not in range(len(plan["learning"]["routes"])):
            return
        path=plan["learning"]
        if path["pick"]!=pick:
            path["pick"]=pick
            a.setdefault("changes",[]).append("排期切换到"+path["routes"][pick]["name"]+"，沿用该路线的分项估时。")

    def observe_conflicts(self):
        for n in self.graph.events:
            if n["id"] in self.graph.checked:continue
            self.graph.checked.add(n["id"])
            self.graph.issue(n["id"],"来源核对","外部判断尚未与所附原文对照","影响资格或路线选择",n["refs"])
        for q in self.graph.pending():
            node=self.graph.nodes[q["target"]]
            if node.get("state") in ("withdrawn","superseded"):
                q.update(status="superseded",closed_at=self.graph.turn)
            elif (q["action"]=="核对原文" and q["origins"]==["程序"]
                  and (node.get("missing") or node.get("relation")=="归属越界")):
                # Preserve the exact verified span. Unsupported extra conditions never enter the decision.
                retained=node.get("retained")
                q.update(status="withheld",decision="仅保留原句" if retained else "隔离待核",
                         closed_at=self.graph.turn,result=retained or "",check="local")
                node.update(held=True,disposition=q["decision"])
            elif q["action"]=="核对原文" and not any(k in self.graph.pages for k in q["refs"]):
                q.update(status="withheld",decision="缺少可对照原文，保留为待核线索",closed_at=self.graph.turn)
        self.add_checks()

    def fill(self):
        if self.scoped_only:return
        done={a["role"] for a in self.artifacts if a["intent"] not in INFORMATION and not a.get("issue")}
        pending=[t for t in self.tasks.values() if t["status"] in OPEN]
        seen={t["intent"] for t in self.tasks.values()}
        def need(intent,question,reason,trigger="new_finding"):
            refs=[a["id"] for a in self.artifacts if a["id"] in self.refs and a["intent"] not in INFORMATION]
            return Coordinator.add(self,dict(intent=intent,question=question,reason=reason,
                trigger=trigger,basis_refs=refs[-8:] or ["USER_GOAL"]), "交付目标")
        for role,intent,question in (
            (P,"profile_overview",self.goal),
            (J,"compare_roles","对照目标岗位原文和已有项目，找出关键差距与可迁移经验。"),
            (I,"verify_premise","寻找和用户目标相关的实际业务案例，说明它如何影响选择。")):
            if role not in done and not any(t["role"]==role and not t.get("event") and not t.get("issue") for t in self.tasks.values()):
                need(intent,question,"还需要"+role+"的独立产物")
        if not {P,J,I}<=done or pending or self.graph.pending():return
        plan,_=current(self)
        if self.rechecking and "review_work" not in seen:
            need("review_work","核验用户提交的作品、可复现结果和分工，说明哪些任务可以验收。","用户主动申请验收")
            return
        if not plan and "draft_path" not in seen:
            need("draft_path","从用户已有经验起步，估算各条备选路线的项目、资源、分项工时和验收。","将岗位差距转化为可执行任务")

    def eligible(self):
        # A partial research report with live findings can inform later work. Failures
        # and empty artifacts never satisfy dependencies.
        ready=super().eligible()
        usable={a["task_id"] for a in self.artifacts if a.get("status")=="partial"
                and any(live(self.graph,f["id"]) for f in a.get("findings",[]))}
        for t in self.tasks.values():
            if t in ready or t["status"]!="pending" or not t.get("event"):continue
            if all(self.tasks[k]["status"] in ("done","resolved") or k in usable or (self.tasks[k].get("peer_probe") and self.tasks[k]["status"]=="partial") for k in t["depends_on"]):
                ready.append(t)
        return ready

    def ready(self):
        self.observe_conflicts()
        self.fill()
        active=self.eligible()+[t for t in self.tasks.values() if t["status"]=="retry_wait"]
        plan,final=current(self)
        if active:
            impacts=[v for v in active if v.get("op")=="impact"]
            if impacts and len(active)>len(impacts):return [v for v in active if v not in impacts]
            if len(impacts)>1:
                primary=impacts[-1]
                primary["merged_events"]=[v["event"] for v in impacts[:-1]]
                for x in impacts[:-1]:
                    x.update(status="done",merged_into=primary["id"])
                    primary["basis_refs"]+=x["basis_refs"]
                return [primary]
            return active
        if not plan or not self.artifacts:return []
        if any(t["status"] in OPEN|{"failed","blocked"} for t in self.tasks.values()):return []
        if final and not self.dirty:return []
        if not final and self.scoped_only:return []
        if not final and getattr(self,"dialogue_enabled",False) and not self.scoped_only:
            from .discourse import spontaneous
            if spontaneous(self,plan):return self.eligible()
        references=[a["id"] for a in self.artifacts if a["id"] in self.refs and a["intent"] not in INFORMATION]
        reason="有了新的依据，更新受影响的建议" if final else "把个人项目、岗位与练习整合为可执行的选择"
        t=Coordinator.add(self,dict(intent="revise_candidates" if final else "finalize_recommendation",
                question=reason,reason=reason,trigger="finalization",basis_refs=references[-10:] or ["USER_GOAL"]),"综合建议")
        return [t] if t else []

    def choose(self,model):
        options=self.ready()
        if not options:return
        def score(t):
            if t.get("addressed"):return 0
            if t.get("event") and t.get("op")!="impact":return 1
            if t.get("issue") or t.get("recheck"):return 2
            if t.get("event"):return 3
            if t["origin"].startswith("A"):return 4
            return 5
        available=[t["id"] for t in options]
        if self.mode=="fixed":
            for _ in ORDER:
                who=ORDER[self.cursor%len(ORDER)]
                self.cursor+=1
                pool=[t for t in options if t["role"]==who]
                self.slots.append(dict(slot=self.cursor,role=who,available=[t["id"] for t in pool]))
                if pool:break
            method="fixed"
        else:
            pool=[t for t in options if score(t)==min(map(score,options))]
            method="user_feedback" if pool[0].get("event") else "delivery"
        t=pool[0]
        reason=t["reason"]
        selector=getattr(model,"select_ready_task",None)
        if self.mode=="dynamic" and selector and score(t)>=4 and len(options)>1:
            # Preserve user, retry and issue precedence. Let the model rank ready work.
            pool=[t]+[v for v in options if v is not t and score(v)>=4]
            t,reason,method=selector(model,self,pool)
        elif self.mode=="dynamic" and len(pool)>1 and score(t)==4 and len(set(x["role"] for x in pool))>1:
            short=dict(goal=self.goal[:300],candidates=[task_summary(v) for v in pool[:4]])
            try:
                v=workflow_ask(model,"dispatch.choose",'在合法请求中选一个最能改变交付的动作。只输出 {"index":0,"reason":"简短业务依据"}。',short,short)
                k=v.get("index")
                if type(k)==int and k in range(len(short["candidates"])):
                    t=pool[k];method="model_within_priority";reason=clean(v.get("reason")) or t["reason"]
            except (ValueError,RuntimeError,AttributeError):
                pass
        joint=t["intent"] in FINAL
        t.update(status="running",cooperative=True,joint=joint)
        if t.get("peer_probe"):method="peer_probe"
        if t.get("op")=="exchange":method="peer_reply" if t["origin"].startswith("A") else "open_discussion"
        if joint:
            t["executor"]="四方合议"
            method="joint_decision"
            reason="各顾问依据本方产物给出意见，程序按用户选择和可行性汇总"
        self.decisions.append(dict(selected=t["id"],role=t.get("executor",t["role"]),available=available,
            candidates=[o["id"]for o in pool],trigger=t["trigger"],reason=reason,question=t["question"],
            method=method,priority=score(t),basis_refs=t["basis_refs"][:],origin=t["origin"]))
        return t

    def completion_gaps(self,handoffs):
        plan,final=current(self)
        gaps=[]
        if any(t["status"] in OPEN|{"failed","blocked"} for t in self.tasks.values()):gaps.append("还有未交付的任务")
        if self.graph.pending():gaps.append("关键证据冲突尚未处理")
        if not self.scoped_only:
            for role in ORDER:
                if not any(a["role"]==role and a["intent"] not in INFORMATION|FINAL and
                           any(live(self.graph,f["id"]) for f in a["findings"]) for a in self.artifacts):
                    gaps.append(role+"缺少有效产物")
        if not plan:gaps.append("缺少可计算的学习计划")
        if not final or not final.get("findings") or not live(self.graph,final["findings"][0]["id"]):
            gaps.append("缺少有据的选择建议")
        else:
            owners={self.graph.nodes[r].get("role") for f in final["findings"] if live(self.graph,f["id"])
                    for r in f["evidence_refs"] if live(self.graph,r)}
            if final.get("council"):
                missing=set(ORDER)-owners
                if missing:gaps.append("仍缺有效意见依据："+"、".join(sorted(missing)))
            elif not {J,L}<=owners or not ({P,I}&owners):gaps.append("缺少岗位、上游依据或工时")
            if self.dirty:gaps.append("新增信息尚未纳入判断")
        return gaps

    def export(self,handoffs):
        data=super().export(handoffs)
        tasks={t["id"]:t for t in data["tasks"]}
        for entry in data["decisions"]:
            action=tasks[entry["selected"]]
            entry.update(result=action.get("artifact_id"),outcome=action["status"],
                         executor=action.get("executor",action["role"]))
        data.update(strategy=self.mode,engine="coop-v9",discussion_turns=self.group_no)
        return data


def summarize(result):
    report=result["report"]
    co=result["coordination"]
    final=next((a for a in reversed(co["artifacts"]) if a["intent"] in FINAL),None)
    if not final:
        report["overview"]=dict(status="阶段稿",items=[])
        return
    state=report.get("decision_state",{})
    state["conditional"]=state.get("conditional",False) or final.get("delivery_type")=="conditional"
    byid=co["evidence"]["nodes"]
    main=[f for f in final["findings"] if byid.get(f["id"],{}).get("leaves") and not byid[f["id"]].get("held")
          and byid[f["id"]].get("state") not in BLOCKED|{"pending","tentative","stale"}]
    report["overview"]=dict(status=("阶段稿" if not state.get("published") else
                           "有条件建议" if state["conditional"] else "可执行建议"),
                           items=[dict(id=f["id"],text=f["statement"],refs=f["evidence_refs"],dimension=f.get("dimension","budget")) for f in main])
    if final.get("council"):
        report["council"]=deepcopy(final["council"])
        if not state.get("published"):
            report["council"]["chosen"]=""
            report["overview"]["items"]=[x for x in report["overview"]["items"] if x["dimension"]!="choice"]
    for section in report["sections"]:
        if section["role"]==J:
            section["data"]["gaps"]=[f["id"] for f in main if f.get("dimension")=="gap"]
