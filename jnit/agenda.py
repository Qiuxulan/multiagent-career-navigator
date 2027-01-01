"""Alternative agenda policies over the same actors, observations and validation."""

from copy import deepcopy

from .coordinator import Coordinator
from .dispatch_rules import SCENARIOS
from .live import priority_task
from .proof import Graph, I, J, L, P, key
from .team import STAGED

ORDER = (P, J, I, L)
JOBS = {"compare_roles", "check_requirements", "explore_roles", "verify_job_evidence"}
INDUSTRY = {
    "verify_premise",
    "compare_industries",
    "assess_risk",
    "verify_industry_evidence",
}
FINAL = "finalize_recommendation"


class Agenda(Coordinator):
    def __init__(self, goal, minimum, policy):
        super().__init__(goal, minimum)
        if policy not in ("fixed", "staged", "evidence", "quality"):
            raise ValueError("未知调度策略")
        self.policy = policy
        self.graph = Graph(goal)
        self.proposals = []
        self.cursor = 0
        self.slots = []
        self.graph.turn = 0
        self.graph.quality = policy == "quality"

    def add(self, proposal, origin):
        from_agent = origin.startswith("A")
        if not from_agent:
            return super().add(proposal, origin)
        item = dict(
            origin=origin, proposal=deepcopy(proposal), turn=len(self.artifacts)
        )
        self.proposals.append(item)
        before = len(self.rejected)
        if not isinstance(proposal, dict):
            item.update(status="拒绝", reason="无效提议")
            return
        action = proposal.get("intent")
        if not isinstance(action, str) or action not in SCENARIOS:
            item.update(status="拒绝", reason="未知动作")
            return
        if self.policy == "staged":
            v = super().add(proposal, origin)
            if v:
                item.update(status="入队", task=v["id"])
            elif len(self.rejected) > before:
                item.update(status="拒绝", reason=self.rejected[-1]["reason"])
            else:
                item.update(status="阶段建议", reason="等待原阶段条件")
            return v
        basis = proposal.get("basis_refs")
        if (
            not isinstance(basis, list)
            or not basis
            or any(not isinstance(r, str) or r not in self.refs for r in basis)
        ):
            item.update(status="拒绝", reason="引用无法定位")
            return
        related = next(
            (
                t
                for t in self.tasks.values()
                if (
                    t["intent"] == action
                    or any(
                        {t["intent"], action} <= g
                        for g in (JOBS, INDUSTRY, {"verify_skill", "revise_profile"})
                    )
                )
                and t["status"] not in ("failed", "replaced")
                and not t.get("issue")
                and (t["status"] != "pending" or t.get("search_constraints", {}) ==
                     proposal.get("search_constraints", {k:proposal[k] for k in
                         ("source_type","required_fields","allowed_hosts") if k in proposal}))
            ),
            None,
        )
        conflict = proposal.get("trigger") == "evidence_conflict"
        probe=[]
        if self.policy=="quality" and related and related["status"]!="pending":
            from .gap_review import allow_probe
            probe=allow_probe(self,action,proposal)
            if probe:
                proposal=dict(proposal,question="只补查"+"、".join(probe)+"尚未核实的证据。"+str(proposal.get("question","")),trigger="blocking_gap")
        if related and not probe and (
            related["status"] == "pending"
            or not conflict
            or set(basis) <= set(related["basis_refs"])
        ):
            if related["status"] == "pending":
                related["basis_refs"] = list(
                    dict.fromkeys(related["basis_refs"] + basis)
                )
                related["question"] = (
                    related["question"]
                    + " 补充核对 "
                    + str(proposal.get("question", ""))[:230]
                )[:1500]
                item.update(status="合并", task=related["id"])
            else:
                item.update(
                    status="拒绝",
                    reason="已有该产物，未提供新的冲突证据",
                    task=related["id"],
                )
            return
        # Defer actions requiring a plan until prerequisites actually exist.
        if action in STAGED or action == "check_prerequisites":
            item.update(status="待依赖", reason="待交付缺口或受影响依据成立后合入")
            return
        managed = self.managed
        self.managed = False
        try:
            v = super().add(proposal, origin)
        finally:
            self.managed = managed
        if v:
            if probe:
                v["probe"]=probe
                item["dimension"]=probe
            item.update(status="入队", task=v["id"])
        else:
            item.update(status="拒绝", reason=self.rejected[-1]["reason"])
        return v

    def ingest(self, task, reply, number):
        a = super().ingest(task, reply, number)
        self.graph.capture(self, a, reply.personal)
        from .publication import (
            separate_observation,
            project_recommendation,
            FINAL as publication_actions,
        )

        for f in list(a["findings"]):
            separate_observation(self, a, f, self.graph.nodes[f["id"]])
        self.graph.nodes[a["id"]]["refs"] = [f["id"] for f in a["findings"]]
        if self.policy == "quality":
            from .capabilities import quarantine, limiting_refs, brief, bind_budget
            from .gap_review import bind
            if getattr(self,"cooperative",False) and a["intent"] in publication_actions:
                self.align(a)
            bind_budget(self,a)
            bind(self,a)
            quarantine(self,a)
            limiting_refs(self,a)
            from .gap_review import comparison_cards
            if not getattr(self,"cooperative",False):comparison_cards(self,a)
            a["capability_snapshot"]=brief(self)
            if not getattr(self,"cooperative",False) and a["role"]==P and not a.get("clarify") and a["intent"]=="verify_skill" and a.get("unresolved") and not any(x.get("clarify") for x in self.artifacts[:-1] if x["role"]==P):
                a["clarify"]={"question":"这些项目里，你具体负责了哪个模块，有能独立重跑的结果吗？","reason":"区分项目成果与个人贡献，避免误判能力。"}
        if a["intent"] in publication_actions:
            a["approved_text"] = project_recommendation(self.graph, a)
            task["status"] = a["status"]
            self.graph.nodes[a["id"]]["state"] = a["status"]
        if self.policy=="quality" and a["intent"] in publication_actions:
            from .capabilities import decision_check
            if not getattr(self,"cooperative",False):a["decision_gaps"]=decision_check(self,a)
        if self.policy in ("evidence","quality") and a.get("issue"):
            self.repair_dependents(a)
        if task.get("event") and task.get("kind") == "time":
            self.graph.epoch += 1
        if task.get("recheck"):
            for i in self.graph.pending(task["role"]):
                if i["id"] in task["recheck"]:
                    i.update(
                        status="resolved" if a.get("learning") else "withheld",
                        result=a["id"],
                        closed_at=number,
                    )
        return a

    def repair_dependents(self, resolution):
        # Only recompute when the newest computed plan actually lost a cited premise.
        prior = next(
            (
                v
                for v in reversed(self.artifacts)
                if v.get("learning", {}).get("routes")
            ),
            None,
        )
        if not prior:
            return
        lost = {
            key(f)
            for f in prior["findings"]
            if f.get("product") == "L03" and f["state"] == "superseded"
        }
        changed = {
            r
            for v in self.graph.changes
            if v["turn"] == self.graph.turn
            for r in v["affected"]
        }
        if not lost.intersection(changed):
            return
        pending = next(
            (
                t
                for t in self.tasks.values()
                if t.get("rebuild_from") == prior["id"] and t["status"] == "pending"
            ),
            None,
        )
        if pending:
            pending["basis_refs"].append(resolution["id"])
            return
        new = super().add(
            dict(
                intent="check_prerequisites",
                question="上游依据已被核改。只重新核算受影响的任务、先修和工时，沿用最新时间，保留无关项目。",
                reason="最新工时表依赖已失效的判断 "
                + ", ".join(sorted(changed & lost)),
                trigger="evidence_conflict",
                basis_refs=[prior["id"], resolution["id"]],
            ),
            "依赖失效",
        )
        if new:
            new["rebuild_from"] = prior["id"]

    def add_checks(self):
        for i in self.graph.pending():
            if i.get("task"):
                continue
            if i["action"]=="重审建议":
                from .live_review import enqueue_decision
                enqueue_decision(self,i)
                continue
            refs = list(dict.fromkeys([i["target"]] + i["refs"]))
            t = dict(
                id="Dcheck" + i["id"],
                role=i["owner"],
                intent="verify_claim",
                status="pending",
                question=i["reason"] + "。" + i["success"],
                reason=i["impact"],
                priority=1,
                basis_refs=refs,
                depends_on=[],
                trigger="evidence_conflict",
                expected_output=i["success"],
                origin="、".join(i["origins"]),
                issue=i["id"],
            )
            if self.policy=="quality" and i["action"]=="核对原文":
                # Several issues on one page can share a read. They keep independent dispositions.
                sources=[ref for ref in i["refs"] if ref in self.graph.pages]
                if len(sources)==1:
                    shared=next((v for v in self.tasks.values() if v.get("issue") and v.get("group_source")==sources[0]
                                 and v["role"]==i["owner"] and v["status"]=="pending" and len(v["issue_ids"])<4),None)
                    if shared:
                        shared["issue_ids"].append(i["id"])
                        shared["basis_refs"]=list(dict.fromkeys(shared["basis_refs"]+refs))
                        i["task"]=shared["id"]
                        continue
                    t.update(group_source=sources[0],issue_ids=[i["id"]])
            if i["action"] == "重新排期":
                t.pop("issue")
                t.update(recheck=[i["id"]], intent="revise_path")
            self.tasks[t["id"]] = t
            i["task"] = t["id"]

    def view(self):
        state = super().view()
        for a in state["artifacts"]:
            a["findings"] = [
                f
                for f in a["findings"]
                if not self.graph.nodes.get(key(f), {}).get("held")
            ]
        if self.policy=="quality":
            from .capabilities import brief,reference_view
            from .gap_review import coverage
            state["coverage"]=coverage(self)
            state["constraints"]=[{k:e.get(k) for k in ("id","kind","topic","text","project_aliases","retired","prior_unranked")} for e in getattr(self,"active_scopes",[])]
            state["capabilities"]=brief(self)
            state["verified_refs"]=reference_view(self)
        return state

    def valid(self):
        return [
            a
            for a in self.artifacts
            if any(f.get("state") != "superseded" for f in a["findings"])
        ]

    def fill(self):
        if not self.artifacts or self.scoped:
            return
        valid = self.valid()
        role_refs = {a["role"]: a["id"] for a in valid}

        def need(action, question, reason, trigger="new_finding"):
            if any(
                t["intent"] == action and t["status"] not in ("replaced", "resolved")
                for t in self.tasks.values()
            ):
                return
            hints = [
                p
                for p in self.proposals
                if p["status"] == "待依赖" and p["proposal"]["intent"] == action
            ]
            refs = list(role_refs.values()) or ["USER_GOAL"]
            for h in hints:
                question += " " + str(h["proposal"].get("question", ""))[:185]
                refs.extend(r for r in h["proposal"]["basis_refs"] if r in self.refs)
            t = super(Agenda, self).add(
                dict(
                    intent=action,
                    question=question,
                    reason=reason,
                    trigger=trigger,
                    basis_refs=list(dict.fromkeys(refs)),
                ),
                hints[0]["origin"] if hints and not self.managed else "交付缺口",
            )
            if t:
                for h in hints:
                    h.update(status="合并", task=t["id"])
                if hints:
                    t["origin"] = hints[0]["origin"]

        seen = {t["intent"] for t in self.tasks.values()}
        if not seen & JOBS:
            need(
                "compare_roles",
                "比较两类实习职责、门槛、技能与待证缺口。",
                "欠缺岗位原文",
            )
        if not seen & INDUSTRY:
            need(
                "verify_premise",
                "核查各方向实际业务场景和适用边界，不外推招聘趋势。",
                "欠缺行业场景",
            )
        if P not in role_refs:
            need("profile_overview", self.goal, "缺少个人画像")
        if not {P, J, I} <= set(role_refs):
            return
        if self.rechecking and "review_work" not in seen:
            need("review_work", "按原方案核查新增作品、归属和验收证据。", "作品变更")
            return
        if self.rechecking and "revise_profile" not in seen:
            need("revise_profile", "根据实测结果更新有依据的个人贡献。", "复验影响画像")
            return
        if any(
            t["status"] in ("pending", "running", "retry_wait") and t["role"] == P
            for t in self.tasks.values()
        ):
            return
        if self.policy=="quality":
            from .capabilities import schedule
            from .gap_review import probe
            if probe(self):return
            if schedule(self):
                return
        if not any(a.get("learning", {}).get("routes") for a in valid):
            need(
                "draft_path",
                "比较两条路径各自的工时、风险和验收，给出主备方案和可复现练习。",
                "需要可核算的学习交付",
            )
            return
        if self.graph.pending() or any(
            t["status"] in ("pending", "retry_wait") for t in self.tasks.values()
        ):
            return
        if not any(a["intent"] == FINAL for a in valid):
            need(
                FINAL,
                "按有效个人证据、岗位资格、行业样本和最新工时作主备选择，写明补证后何时反转。逐项标明引用。",
                "仍缺跨顾问选择与改选条件",
                "finalization",
            )
            return
        last = next(a for a in reversed(valid) if a["intent"] == FINAL)
        newer = valid[valid.index(last) + 1 :]
        if any(
            a.get("issue") or a["intent"] in ("revise_profile", "verify_skill")
            for a in newer
        ):
            need(
                "revise_candidates",
                "仅重审补查后受影响的决定，说明是否改选。",
                "最终推荐后出现新证据",
                "evidence_conflict",
            )
        elif last.get("change_plan") and "finalize_plan" not in seen:
            need(
                "finalize_plan",
                "只调整主线、验收及补救。",
                "建议与已选学习路线冲突",
                "evidence_conflict",
            )

    def choose(self, model):
        if self.scoped and self.policy!="quality":
            return super().choose(model)
        if self.scoped and self.policy=="quality":
            from .goal_loop import gap_tasks
            gap_tasks(self)
        self.add_checks()
        if self.policy=="quality":
            for task in self.tasks.values():
                if task.get("issue_ids") and task["status"]=="pending":
                    task["issue_ids"]=[k for k in task["issue_ids"] if any(x["id"]==k for x in self.graph.pending())]
                    if task["issue_ids"]:task["issue"]=task["issue_ids"][0]
                if task.get("issue") and task["status"]=="pending" and not any(i["id"]==task["issue"] for i in self.graph.pending()):
                    task["status"]="replaced"
        if self.policy == "staged":
            choices = self.eligible()
            t = super().choose(model)
            if t:
                self.decisions[-1]["available"] = [key(x) for x in choices] + [
                    r
                    for r in self.decisions[-1]["candidates"]
                    if r not in {key(x) for x in choices}
                ]
            return t
        self.fill()
        candidates = self.eligible() + [
            t for t in self.tasks.values() if t["status"] == "retry_wait"
        ]
        if not candidates:
            return
        offered = [key(t) for t in candidates]
        if self.policy == "fixed":
            for _ in ORDER:
                role = ORDER[self.cursor % 4]
                self.cursor += 1
                current = [t for t in candidates if t["role"] == role]
                self.slots.append(
                    dict(
                        slot=self.cursor, role=role, available=[key(t) for t in current]
                    )
                )
                if current:
                    break
            candidates = current
        elif any(t.get("event") for t in candidates if t["status"] == "pending"):
            return priority_task(self)

        def rank(t):
            # No model has authority to override a dependency or stale a user update.
            return (
                t["priority"],
                -sum(t["id"] in o["depends_on"] for o in candidates),
                int(t["intent"] in (JOBS | INDUSTRY)),
                int(not t["origin"].startswith("A")),
            )

        if self.policy=="quality":
            def rank(t):
                return (t["priority"],0 if t.get("issue") else 1,
                    -sum(t["id"] in o["depends_on"] for o in candidates),
                    -len(set(t["basis_refs"]).intersection(self.refs)))
        ordered = sorted(candidates, key=rank)
        best = [t for t in ordered if rank(t) == rank(ordered[0])]
        selected = best[0]
        method = "fixed" if self.policy == "fixed" else "evidence"
        reason = (
            "固定轮询，本角色内优先处理缺口。"
            if method == "fixed"
            else "按用户条件、冲突、影响范围和取证成本排序。"
        ) + selected["reason"]
        if self.policy=="quality":
            method="quality"
            reason="按变更、冲突、证据缺口和受影响判断排序。"+selected["reason"]
        if len(best) > 1 and method in ("evidence","quality"):
            from .context_budget import task_summary, workflow_ask

            data = dict(goal=self.goal, candidates=[task_summary(t) for t in best][:5])
            try:
                reply = workflow_ask(
                    model,
                    "dispatch.choose",
                    '只返回 JSON {"index":0,"reason":"依据"}。在同级合法候选中选最能改变决策的一项。',
                    data,
                    data,
                )
                idx = reply.get("index")
                if type(idx) == int and 0 <= idx < len(data["candidates"]):
                    selected = best[idx]
                    reason = str(reply.get("reason"))[:240]
                    method = "model_within_priority"
            except (RuntimeError, ValueError, TypeError, AttributeError):
                pass
        selected["status"] = "running"
        self.decisions.append(
            dict(
                available=offered,
                candidates=[key(t) for t in best],
                selected=key(selected),
                role=selected["role"],
                trigger=selected["trigger"],
                basis_refs=selected["basis_refs"],
                priority=selected["priority"],
                question=selected["question"],
                scores={key(t): rank(t) for t in candidates},
                method=method,
                reason=reason,
            )
        )
        return selected

    def completion_gaps(self, handoffs):
        if self.scoped:
            gaps=super().completion_gaps(handoffs)
            if self.policy=="quality" and not all(t.get("kind")=="question" for t in self.tasks.values()):
                from .goal_loop import status
                gaps.extend(status(self))
                if self.graph.pending():gaps.append("关键质疑待处置")
            return list(dict.fromkeys(gaps))
        if self.policy == "staged":
            return super().completion_gaps(handoffs)
        gaps = []
        for role in ORDER:
            if not any(
                a["role"] == role and not a.get("issue") and a.get("findings")
                for a in self.valid()
            ):
                gaps.append(role + "缺少交付")
        if any(
            t["status"] in ("pending", "running", "failed", "blocked", "retry_wait")
            for t in self.tasks.values()
        ):
            gaps.append("仍有未完成任务")
        if self.graph.pending():
            gaps.append("关键质疑待处置")
        if not any(a.get("learning", {}).get("routes") for a in self.valid()):
            gaps.append("没有可计算路线")
        final = [
            f
            for a in self.valid()
            if a["intent"] in (FINAL,"revise_candidates","feedback_impact")
            for f in a["findings"]
            if f["state"] != "superseded"
        ]
        if not final:
            gaps.append("缺少有效推荐")
        if not any(
            self.ref_owner.get(r) in (P, I, L) and self.graph.trace(r)
            for f in final
            for r in f["evidence_refs"]
        ):
            gaps.append("推荐未引用可回溯的跨角色判断")
        if self.policy=="quality":
            from .capabilities import decision_check
            from .publication import FINAL as actions
            last=next((a for a in reversed(self.artifacts) if a["intent"] in actions),None)
            if last:
                from .goal_loop import status
                gaps.extend(status(self))
        if handoffs < self.min_handoffs:
            gaps.append("未达到指定转交数")
        return gaps

    def replenish(self, model, handoffs):
        if (self.scoped and self.policy!="quality") or self.policy == "staged":
            return super().replenish(model, handoffs)
        g = self.completion_gaps(handoffs)
        caveats = any(i["status"] == "withheld" for i in self.graph.issues) or any(
            a.get("unresolved") for a in self.artifacts
        )
        self.stop_reason = (
            "；".join(g)
            if g
            else "已限定争议或保留未知项，条件性交付"
            if caveats
            else "关键交付、交叉引用和冲突处理完成"
        )
        return not g

    def export(self, handoffs):
        for p in self.proposals:
            if p.get("status") in ("待依赖", "阶段建议"):
                t = next(
                    (
                        x
                        for x in self.tasks.values()
                        if x["intent"] == p["proposal"]["intent"]
                        and x.get("artifact_id")
                    ),
                    None,
                )
                if t and self.policy == "staged":
                    p.update(status="阶段处理", task=key(t))
                else:
                    p.update(status="未采纳", reason="没有成立的新增依赖或阻塞")
        return dict(
            super().export(handoffs),
            **self.shared_board(),
            policy=self.policy,
            evidence=self.graph.export(),
            proposals=self.proposals,
            slots=self.slots,
        )

    def shared_board(self):
        if self.policy!='quality':return {}
        from .capabilities import table
        from .gap_review import coverage
        return {'capabilities':table(self.graph),'coverage':coverage(self)}
