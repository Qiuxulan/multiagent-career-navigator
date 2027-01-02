"""Event-driven collaboration over existing roles and the verifiable artifact graph.

Only work that can change a deliverable is scheduled. The fixed comparator uses
the same actions, evidence, permissions and stop conditions, with cyclic slots.
"""
from copy import deepcopy
import json
import re

from .agenda import Agenda, P, J, I, L, JOBS, INDUSTRY, ORDER
from .coordinator import Coordinator
from .dispatch_rules import SCENARIOS
from .publication import FINAL, BLOCKED, is_final_artifact
from .goal_loop import current
from .capabilities import live
from .context_budget import workflow_ask, task_summary
from .deliverables import clean

OPEN = {"running","pending","retry_wait"}
INFORMATION = {"feedback_respond","feedback_confirm","feedback_boundary"}


def owner_for(goal, default, has_materials=True):
    # An explicit address takes precedence; otherwise match the actual opening question.
    if default != P:
        return default
    text = str(goal or "")
    head = text[:80]
    explicit_narrow = bool(
        re.match(r"^\s*(?:行业前景|行业分析|行业趋势|岗位要求|岗位职责|职责对比|职业比较|学习路径|学习规划|学习计划)", head)
        or re.search(r"只(?:回答|问|看|分析)(?:行业|岗位|学习)|不需要.{0,10}个人|无需.{0,10}个人", text)
    )
    mentions_personal = bool(
        re.search(r"结合.{0,12}(?:项目|材料|简历|资料|代码|报告)|我的项目|个人材料|个人画像|简历|我上传|这份.{0,10}(?:项目|材料|简历|资料)", text[:160])
    )
    comprehensive = bool(
        re.search(r"实习|求职|投递|适合|方向|比较|对比", text)
        and re.search(r"学习|计划|方案|路径|规划|准备|验收|周|小时", text)
    )
    if has_materials and not explicit_narrow and (mentions_personal or comprehensive):
        return P
    if re.search("只(?:回答|问|看|分析)行业|行业前景|行业分析|行业趋势|商业落地|发展趋势|哪些企业在", head):
        return I
    if re.search("岗位要求|岗位职责|职责对比|职业比较|职位描述|招聘条件|岗位原文|岗位对比", head):
        return J
    if re.search("学习路径|学习规划|学习计划|学习路线|先修|学习投入|怎么学|课程表", head) and not re.search("简历|项目材料|个人画像|岗位原文|招聘", head):
        return L
    if not has_materials:
        stripped = re.sub(r"(?:没有|缺少|无需|不用|不要|不需要|不看|不含).{0,6}(?:个人材料|个人资料|个人画像|简历|个人分析)", "", text[:220])
        if not re.search("简历|我的项目|我做过|我参与|个人材料|个人画像|个人分析|分工|论文", stripped):
            if re.search("行业|商业落地|发展趋势|前景|企业案例|市场规模", stripped):
                return I
            if re.search("岗位|职责|招聘|实习|薪资|门槛|JD", stripped, re.I):
                return J
            if re.search("学习|先修|课程|路线|工时|计划", stripped):
                return L
    return default


def time_dependent(a, f):
    return (a["role"] == L and (f.get("product") == "L03" or a["intent"]=="feedback_confirm")
            or a["intent"] in FINAL and (f["id"].endswith("Fcost") or f.get("dimension")=="budget"))


def restore_pending(c, box, tasks):
    """Rebind receipt/issue ids only to runnable tasks. A missing id must never suppress a check."""
    c.completed_history=[dict(intent=t["intent"],question=t["question"],status=t["status"]) for t in tasks or [] if t["status"] in ("done","resolved","partial")]
    c.request_issues=[r for a in c.artifacts for r in a.get("request_issues",[])]
    records={e["id"]:e for e in box.receipts}
    for a in c.artifacts:
        if a.get("branch"):continue
        for k,v in (a.get("planning_context") or {}).items():
            if k in ("directions","location","career_stage","horizon","weekly_hours","hard_constraints","soft_preferences","priorities"):
                c.context.setdefault(k,v)
    from .decision_state import apply_budget
    for ev in box.receipts:
        if ev.get("retired_by") or ev.get("status")=="已被更新替代" or ev.get("kind")=="explore":continue
        if ev.get("kind")=="eligibility":c.context["用户确认的岗位条件"]=ev["text"]
        if ev.get("clarification") and ev.get("status")=="待确认":
            c.__dict__.setdefault("clarifications_due",{})["time" if ev.get("uncertain_time") else "direction"]=ev["clarification"]
        if ev.get("selected_route"):
            c.context.pop("用户指定职业目标",None)
            c.context["用户已选方向"]=ev["selected_route"]
        if ev.get("career_choice"):
            c.context.pop("用户已选方向",None)
            c.context["用户指定职业目标"]=ev["career_choice"]
        if ev.get("preference_recorded"):c.context["用户表达的职业偏好"]=ev["text"]
        if ev.get("new_budget") and "time" in ev.get("intents",[]):
            if ev.get("key")=="constraints" and "budget_text" not in ev:
                from .intent_state import interpret
                from .study_time import budget
                recovered=interpret(ev,{},dict(kind="time",owner=L,intents=["time"],simulation=False))
                if not recovered.get("budget_text"):
                    c.context["用户确认的岗位条件"]=ev["text"]
                    if not c.context.get("effective_budget"):apply_budget(c,budget(c.goal),"USER_GOAL")
                    continue
            apply_budget(c,ev["new_budget"],ev["id"])
    # Resume a failed task or the last failed visible response, never replay completed work.
    answers={a.get("task_id"):a["answer_check"] for a in c.artifacts if a.get("answer_check")}
    last={t.get("answer_repair") for t in tasks or [] if t.get("answer_repair")}
    for old in tasks or []:
        answer=answers.get(old["id"],{})
        unresolved=(answer.get("answered") is False and old["id"] not in last and
                    records.get(old.get("event"),{}).get("status")=="待核实")
        if (old["status"] not in OPEN and old["status"]!="failed" and not unresolved) or old.get("issue") or old.get("peer_repair"):
            continue
        t=deepcopy(old)
        if unresolved:
            from .dialog import short_id
            t.update(id="D"+short_id(),answer_repair=old["id"],reason=answer["gap"],
                     question=t.get("original_question") or answer["question"])
            t.pop("artifact_id",None)
        if old["status"]=="failed":t.pop("failure_count",None)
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
        self.experiment=""
        self.graph.cooperative=True
        self.has_personal_materials=True
        self.dirty=set()
        self.scoped_only=False
        self.group_no=0
        self.previous=None
        self.previous_event=None

    def view(self):
        data=super().view()
        from .negotiation import positions
        from .influence import pending,outlook_context
        data["industry_evidence"]=outlook_context(self)
        data["positions"]=positions(self)
        data["pending_impacts"]=pending(self)
        data["experiment"]=self.experiment
        data["planning_context"]=self.context
        data["decision_refs"]=[k for k in self.graph.nodes if live(self.graph,k)]
        return data

    def opening(self,role,*,has_materials=True):
        self.has_personal_materials=bool(has_materials)
        from .study_time import budget
        from .decision_state import apply_budget
        original=budget(self.goal)
        if original["confirmed"] and not self.context.get("effective_budget"):
            apply_budget(self,original,"USER_GOAL")
        return super().opening(owner_for(self.goal,role,has_materials=has_materials) if self.mode=="dynamic" else P)

    def _personal_gate(self,proposal,origin):
        """Prevent downstream agents from repeatedly querying Personal Analysis for absent skills or minor details."""
        action=proposal.get("intent")
        if action not in ("verify_skill","revise_profile"):
            return None,None
        if not (origin.startswith("A") or origin=="问题缺口"):
            return None,None
        if not self.has_personal_materials:
            return "reject","当前讨论未提供可深读的本地原始材料，未展示技能或细节按缺口处理，不向个人分析追问"
        if proposal.get("trigger") not in ("condition_changed","evidence_conflict"):
            question = str(proposal.get("question",""))
            impact = str(proposal.get("reason",""))
            attribution = re.search(r"分工|独立完成|本人贡献|个人贡献|训练日志|运行日志",question)
            decision = re.search(r"署名|作者|简历|硬性|必须|明确要求|矛盾|冲突|门槛|复现失败|若|否则|改为|改选|切换",self.goal+" "+impact)
            if (attribution and not decision and re.search("约定|假设|未核|没有明确|缺少分工", impact)
                    and any(f.get("state")=="assumed" and f.get("provenance") in ("项目参与约定","课程掌握约定")
                            and live(self.graph,f.get("id")) for a in self.artifacts
                            if a["role"]==P and not a.get("branch") for f in a.get("findings",[]))):
                return "reject","已有可用于判断方向的经历。请说明何种分工结论会改变具体决策，必要时再查。"
            from difflib import SequenceMatcher
            def canonical(q):
                return re.sub(r"[\W_]|请|帮我|再查|确认|核查|核实|检查|是否", "", str(q).casefold())
            query = canonical(proposal.get("question",""))
            for t in self.tasks.values():
                if t["intent"] != action or t.get("feedback_return") or t.get("event"):
                    continue
                if t["status"] not in ("done","pending","partial") or not query:
                    continue
                old = canonical(t["question"])
                if (re.findall(r"[a-z0-9]+",query) != re.findall(r"[a-z0-9]+",old)
                        or (query != old and (len(query)<25 or SequenceMatcher(None, query, old).ratio() < .97))):
                    continue
                if t["status"] == "pending":
                    return "merge", t
                refs = proposal.get("basis_refs") or []
                if not isinstance(refs,list):continue
                if any(isinstance(r,str) and r not in t["basis_refs"] and live(self.graph,r)
                       for r in refs):
                    continue
                return "reject", "同一事实已有核查记录，未提供新的有效判断或条件变化"
        return None,None

    def add(self,proposal,origin):
        proposal=self.normalize_request(proposal,origin)
        if origin=="问题缺口" or origin.startswith("A"):
            from .agenda_memory import repeated
            prior=repeated(self,proposal)
            if prior:
                if prior["status"]=="pending":
                    source=next((a for a in self.artifacts if a["id"]==origin),None)
                    if source and source["role"]!=prior["role"] and not prior.get("feedback_return"):
                        record=dict(artifact=origin,role=source["role"],question=str(proposal.get("question","")),
                                    impact=str(proposal.get("reason","")))
                        if record not in prior.setdefault("return_requests",[]):prior["return_requests"].append(record)
                self.proposals.append(dict(origin=origin,proposal=deepcopy(proposal),turn=len(self.artifacts),
                    status="合并" if prior["status"]=="pending" else "复用",task=prior["id"],reason="同一问题已有对应处理"))
                return prior if prior["status"]=="pending" else None
        if not origin.startswith("A"):
            if isinstance(proposal,dict) and origin=="问题缺口":
                verdict,info=self._personal_gate(proposal,origin)
                if verdict=="reject":
                    self.proposals.append(dict(origin=origin,proposal=deepcopy(proposal),turn=len(self.artifacts),status="拒绝",reason=info))
                    return None
                if verdict=="merge":
                    q=str(proposal.get("question","")).strip()
                    if q and q not in info["question"]:
                        info["question"]=(info["question"]+"；另需一并核对："+q)[:1500]
                    refs=proposal.get("basis_refs") or []
                    if isinstance(refs,list):
                        info["basis_refs"]=list(dict.fromkeys(info["basis_refs"]+[r for r in refs if r in self.refs]))
                    self.proposals.append(dict(origin=origin,proposal=deepcopy(proposal),turn=len(self.artifacts),status="合并",task=info["id"]))
                    return info
            return Coordinator.add(self,proposal,origin)
        item=dict(origin=origin,proposal=deepcopy(proposal),turn=len(self.artifacts))
        self.proposals.append(item)
        if not isinstance(proposal,dict):
            item.update(status="拒绝",reason="协作请求不是对象")
            return
        action=proposal.get("intent")
        if action in ("finalize_recommendation", "feedback_impact"):
            item.update(status="待核查",reason="先检查用户问题和未完成请求，再汇总")
            return
        verdict,info=self._personal_gate(proposal,origin)
        if verdict=="reject":
            item.update(status="拒绝",reason=info)
            return
        # Merge only the same question with the same action and search scope.
        # A shared role or product is not evidence that two questions are identical.
        related=info if verdict=="merge" else next((t for t in self.tasks.values() if t["status"]=="pending"
                      and t["intent"]==action and t["question"].strip()==str(proposal.get("question","")).strip()
                      and t.get("search_constraints",{})==proposal.get("search_constraints",{})),None)
        managed=self.managed
        self.managed=False
        try:
            task=Coordinator.add(self,proposal,origin)
        finally:
            self.managed=managed
        if not task:
            item.update(status="拒绝",reason=self.rejected[-1]["reason"])
            return
        if related and related is not task:
            related["basis_refs"]=list(dict.fromkeys(related["basis_refs"]+task["basis_refs"]))
            if verdict=="merge" and task["question"] not in related["question"]:
                related["question"]=(related["question"]+"；另需一并核对："+task["question"])[:1500]
            self.tasks.pop(task["id"])
            task=related
        source_id=origin.split()[0]
        source=next((a for a in self.artifacts if a["id"]==source_id),None)
        if source and source["role"]!=task["role"] and not str(action).startswith("audit_"):
            task.setdefault("return_requests",[])
            request=dict(artifact=source_id,role=source["role"],question=proposal["question"],
                         impact=proposal["reason"])
            if request not in task["return_requests"]:task["return_requests"].append(request)
        if proposal.get("goal_id") and any(q["id"]==proposal["goal_id"] for q in getattr(self,"goal_questions",[])):
            task["goal_id"]=proposal["goal_id"]
        item.update(status="合并" if related else "入队",task=task["id"])
        return task

    def return_results(self,task,artifact):
        if task.get("returns_sent") or not task.get("return_requests"):
            return
        # A partial lookup returns its boundary as well, without waiting for the user.
        if task["status"] not in ("done","partial","blocked","resolved"):
            return
        for request in task["return_requests"]:
            if request.get("already_used"):continue
            origin_art=next((a for a in self.artifacts if a["id"]==request["artifact"]),None)
            # Opening profile_overview hands personal facts downstream; downstream searches
            # do not rewrite local materials. Downstream roles ask verify_skill explicitly if needed.
            if request["role"]==P and origin_art and origin_art.get("intent")=="profile_overview":
                continue
            note=task.get("deferred")
            if note:
                request=dict(request,question=request["question"]+" 现有证据边界："+note["reason"]+
                    "。重开条件："+note["reopen"]+"。可先："+note["alternative"])
            waiting=next((t for t in self.tasks.values() if t.get("feedback_return")
                          and t.get("request_artifact")==request["artifact"] and t["status"]=="pending"),None)
            if waiting:
                waiting["basis_refs"]=list(dict.fromkeys(waiting["basis_refs"]+[artifact["id"]]))
                waiting["question"]+=" 另一个协作问题也已返回："+request["question"][:650]
                continue
            action={P:"revise_profile",J:"revise_candidates",I:"verify_premise",L:"revise_path"}[request["role"]]
            explicit=next((v for v in self.tasks.values() if v["status"]=="pending"
                and v["intent"]==action and v.get("origin")==artifact["id"]
                and not v.get("event") and not v.get("search_constraints")),None)
            if explicit:
                explicit.update(feedback_return=True,request_artifact=request["artifact"],returned_task=task["id"])
                explicit["basis_refs"]=list(dict.fromkeys(explicit["basis_refs"]+[request["artifact"],artifact["id"]]))
                explicit["question"]+=" 同时说明这次返回如何影响原问题："+request["question"]
                explicit.pop("return_requests",None)
                continue
            follow=Coordinator.add(self,dict(intent=action,
                question="回应原协作请求并修订原判断。原问题："+request["question"]+
                         "。影响："+request["impact"]+"。仅使用返回的有效证据；未找到时保留边界，不要求用户补全普通缺口。",
                reason="被请求角色已返回，核对是否改变原结论",trigger="new_finding",
                basis_refs=[request["artifact"],artifact["id"]]),"协作返回")
            if follow:follow.update(feedback_return=True,request_artifact=request["artifact"],returned_task=task["id"])
        task["returns_sent"]=True

    def ingest(self,task,reply,number):
        if task.get("event") and task.get("intent")=="feedback_impact":
            reply.artifact["local_update"]=True
        if task.get("pending_boundary"):
            reply.artifact.setdefault("unresolved",[]).append(task["pending_boundary"])
        a=super().ingest(task,reply,number)
        a["cooperative"]=True
        if a.get("search_trace"):a["investigated"]=task["question"][:220]
        if self.context.get("effective_budget"):
            from .decision_state import apply_budget
            apply_budget(self,self.context["effective_budget"],self.context["budget_event"])
        from .agenda_memory import evidence_version
        task["result_version"]=evidence_version(self)
        from .negotiation import record
        record(self,task,a)
        if self.experiment!="no_callback":
            self.return_results(task,a)
        from .council import visible_voice
        a["speaker_text"]=visible_voice(self,a)
        if a.get("problem_driven") and is_final_artifact(a):
            a["speaker"]="综合结论"
            a["speaker_text"]=a.get("message",a.get("brief",""))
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
            if a.get("findings") and not a.get("problem_driven") and len(a["contributors"])<4:
                a["speaker_text"]="本轮先保留阶段性建议，还缺"+"、".join(r for r in ORDER if r not in a["contributors"])+"的有效依据。"
        if a["intent"]=="feedback_respond":
            # Never present unsupported material as a live personal claim.
            if not any(live(self.graph,f["id"]) for f in a["findings"]) and any(f.get("quarantined") for f in a["findings"]):
                a["speaker_text"]="关于“"+task["question"]+"”，本次回答涉及未核实的个人贡献，已暂缓采用。"
                a["verdict"]="待核实"
        if a["intent"]=="feedback_revise_profile":
            declaration=next((f for f in a["findings"] if f.get("provenance")=="用户自述"),None)
            if declaration:
                a["speaker_text"]="已将你的补充记入个人经历："+(declaration.get("quote") or declaration["statement"])[:160]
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
        if is_final_artifact(a) and task.get("finalize_approved"):
            self.dirty.clear()
            a["delivery_type"]=reply.artifact.get("delivery_type","conditional")
            a["goal_checked"]=True
            a["goal_checks"]=deepcopy(self.goal_review.get("checks",[]))
        elif not a.get("branch") and a["intent"] not in INFORMATION and current(self)[1]:
            self.dirty.add(a["id"])
        # Only surface an actual cross-role dispatch. Do not generate fake exchanges.
        request=next((p["proposal"] for p in self.proposals if p.get("origin")==a["id"] and p["status"]=="入队"
                      and SCENARIOS.get(p["proposal"].get("intent"),[a["role"]])[0]!=a["role"]),None)
        if request and not task.get("event") and not task.get("issue"):
            a["speaker_text"]+=" @"+SCENARIOS[request["intent"]][0]+" "+request["question"]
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
        # Work originates from a question, a request, a returned result or an
        # evidence conflict. There is no role-completeness fallback.
        return

    def review_goal(self,model):
        if getattr(self,"clarifications_due",None):return False
        from .problem_loop import review_goal
        return review_goal(self,model)

    def eligible(self):
        # A partial research report with live findings can inform later work. Failures
        # and empty artifacts never satisfy dependencies.
        ready=super().eligible()
        usable={a["task_id"] for a in self.artifacts if a.get("status")=="partial"
                and any(live(self.graph,f["id"]) for f in a.get("findings",[]))}
        for t in self.tasks.values():
            if t in ready or t["status"]!="pending" or not (t.get("event") or t.get("feedback_return")):continue
            if all(self.tasks[k]["status"] in ("done","resolved") or k in usable or (self.tasks[k].get("peer_probe") and self.tasks[k]["status"]=="partial") for k in t["depends_on"]):
                ready.append(t)
        return ready

    def ready(self):
        for task in self.tasks.values():
            if task["status"]=="pending" and task.get("finalize_approved") and (
                    task.get("approved_artifacts",[a["id"] for a in self.artifacts]) != [a["id"] for a in self.artifacts]
                    or task.get("approved_context",json.dumps(self.context,ensure_ascii=False,sort_keys=True,default=str)) != json.dumps(self.context,ensure_ascii=False,sort_keys=True,default=str)):
                task["status"]="replaced"
                self.goal_review=dict(ready=False,gaps=["汇总前收到新信息，需要重新核对原问题"])
                self.review_signature=None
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
        return []

    def choose(self,model):
        options=self.ready()
        if self.experiment!="no_interim" and options and not any(
                t.get("event") or t.get("issue") or t.get("finalize_approved")
                or t.get("addressed") or t["status"]=="retry_wait" for t in options):
            # Work can be continuously replenished by peer replies. Check uncovered
            # questions without preselecting a role or authorising early completion.
            count = len(self.artifacts)
            if count >= getattr(self, "_next_review", 2):
                from .problem_loop import review_goal
                review_goal(self, model, interim=True)
                self._next_review = count + (4 if getattr(self,"goal_questions",[]) else 3)
                options = self.ready()
        if options and self.experiment!="no_callback":
            from .decision_gate import decisions
            if decisions(self,model,options):
                self.review_signature=None
                options=self.ready()
        if not options:
            self.review_goal(model)
            options=self.ready()
        if not options:return
        from .agenda_memory import bundle_revisions
        from .negotiation import fold_comparisons
        options=fold_comparisons(self,bundle_revisions(self,options))
        def score(t):
            if t.get("addressed"):return 0
            if t.get("event") and t.get("op")!="impact":return 1
            if t.get("issue") or t.get("recheck"):return 2
            if t.get("event"):return 3
            if t["origin"].startswith("A"):return 4
            return 5
        for candidate in options:
            candidate.setdefault("ready_at", len(self.artifacts))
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
        waiting = max((len(self.artifacts)-v["ready_at"] for v in options), default=0)
        aged = self.mode=="dynamic" and score(t)>=4 and waiting>=3
        use_arbiter=(self.mode=="dynamic" and score(t)>=4 and len(options)>1
                     and getattr(model,"delivery_enabled",False) and not getattr(model,"select_ready_task",None))
        if aged and not use_arbiter:
            pool=[v for v in options if len(self.artifacts)-v["ready_at"]==waiting]
            t=pool[0]
            method="waiting"
            reason=f"这一问题已等待 {waiting} 次交付。" + t["reason"]
        selector=getattr(model,"select_ready_task",None)
        if use_arbiter:
            from .negotiation import arbitrate
            pool=[v for v in options if score(v)>=4]
            t,reason,method=arbitrate(self,model,pool)
            if t is None:
                from .problem_loop import review_goal
                self.arbiter_review=dict(action=method,reason=reason[:260])
                self.review_signature=None
                try:
                    review_goal(self,model,interim=True)
                finally:
                    self.arbiter_review=None
                options=self.ready()
                if not options:
                    self.review_goal(model)
                    options=self.ready()
                if not options:return
                for item in options:item.setdefault("ready_at",len(self.artifacts))
                available=[v["id"] for v in options]
                pool=options
                if min(map(score,options))<4 or len(options)==1:
                    t=min(options,key=score)
                    reason=t["reason"]
                    method="goal_recheck"
                else:
                    t,reason,method=arbitrate(self,model,pool,reviewed=True)
        elif not aged and self.mode=="dynamic" and selector and score(t)>=4 and len(options)>1:
            # Preserve user, retry and issue precedence. Let the model rank ready work.
            pool=[t]+[v for v in options if v is not t and score(v)>=4]
            t,reason,method=selector(model,self,pool)
        elif not aged and self.mode=="dynamic" and len(pool)>1 and score(t)==4 and len(set(x["role"] for x in pool))>1:
            short=dict(goal=self.goal[:300],candidates=[task_summary(v) for v in pool[:4]])
            try:
                v=workflow_ask(model,"dispatch.choose",'在合法请求中选一个最能改变交付的动作。只输出 JSON {"index":0,"reason":"简短业务依据"}。',short,short)
                k=v.get("index")
                if type(k)==int and k in range(len(short["candidates"])):
                    t=pool[k];method="model_within_priority";reason=clean(v.get("reason")) or t["reason"]
            except (ValueError,RuntimeError,AttributeError):
                pass
        joint=t["intent"]=="finalize_recommendation"
        t.update(status="running",cooperative=True,joint=joint,problem_driven=True)
        if t.get("peer_probe"):method="peer_probe"
        if t.get("op")=="exchange":method="peer_reply" if t["origin"].startswith("A") else "open_discussion"
        if joint:
            t["executor"]="综合结论"
            method="joint_decision"
            reason="依据已完成的问题和仍有效的判断回应用户目标"
        self.decisions.append(dict(selected=t["id"],role=t.get("executor",t["role"]),available=available,
            candidates=[o["id"]for o in pool],trigger=t["trigger"],reason=reason,question=t["question"],
            consideration=[dict(id=v["id"],role=v["role"],action=v["intent"],age=len(self.artifacts)-v["ready_at"],
                                reason="已选" if v is t else "候选未选" if v in pool else "受优先级或依赖约束") for v in options],
            method=method,priority=score(t),basis_refs=t["basis_refs"][:],origin=t["origin"]))
        return t

    def completion_gaps(self,handoffs):
        _,final=current(self)
        gaps=list(getattr(self,"clarifications_due",{}).values())
        if any(r["status"]=="open" for r in self.request_issues):gaps.append("仍有协作请求未修复或未说明处理依据")
        if any(t["status"] in OPEN|{"failed","blocked"} for t in self.tasks.values()):
            gaps.append("还有未闭环的协作或恢复任务")
        gaps.extend(item["gap"] for item in getattr(self,"answer_checks",{}).values() if not item["answered"])
        if self.graph.pending():gaps.append("关键证据冲突尚未处理")
        if not final or not any(live(self.graph,f["id"]) for f in final.get("findings",[])):
            gaps.append("缺少回应用户问题的有据结论")
        if self.dirty:gaps.append("新增信息尚未纳入结论")
        selected=self.context.get("用户已选方向")
        if selected:
            from .negotiation import comparison
            active=comparison(self.artifacts,{k for k in self.graph.nodes if live(self.graph,k)})
            if active.get("主线")!=selected or active.get("比较稿"):
                gaps.append("尚未按用户最新选择完成排期："+selected)
        review=getattr(self,"goal_review",{})
        if not review.get("ready"):
            gaps.extend(review.get("gaps") or ["用户问题的完成情况尚未核查"])
        return list(dict.fromkeys(gaps))

    def export(self,handoffs):
        data=super().export(handoffs)
        from .negotiation import positions
        from .influence import pending
        data["board"]=dict(pending_impacts=pending(self),blocked_repeats=getattr(self,"stalled",[]),positions=positions(self),questions=getattr(self,"goal_questions",[]),
                            history=[dict(artifact=a["id"],**a["exchange_record"]) for a in self.artifacts if "exchange_record" in a])
        tasks={t["id"]:t for t in data["tasks"]}
        for entry in data["decisions"]:
            action=tasks[entry["selected"]]
            entry.update(result=action.get("artifact_id"),outcome=action["status"],
                         executor=action.get("executor",action["role"]))
        data.update(decision_log=deepcopy(getattr(self,"decision_log",[])),answer_checks=getattr(self,"answer_checks",{}),experiment=self.experiment,strategy=self.mode,engine="coop-v10",request_issues=deepcopy(self.request_issues),goal_review=deepcopy(getattr(self,"goal_review",{})),
                    goal_reviews=deepcopy(getattr(self,"goal_reviews",[])),discussion_turns=self.group_no)
        return data


def summarize(result):
    report=result["report"]
    co=result["coordination"]
    final=next((a for a in reversed(co["artifacts"]) if is_final_artifact(a)),None)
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
