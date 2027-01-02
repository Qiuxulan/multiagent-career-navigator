from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from jnit.cooperation import Collaboration
from jnit.decision_gate import decisions
from jnit.plan_ledger import synchronize,validate
from jnit.problem_loop import review_goal
from jnit.study_time import budget


class DeliveryTests(TestCase):
    def setUp(self):
        self.c=c=Collaboration("比较方向")
        c.refs.update(["A1","A2","A1F1","A2F1"])
        for i,role in enumerate(["职业匹配","行业分析"],1):
            c.artifacts.append(dict(id=f"A{i}",role=role,status="done",intent="compare_roles",
                                    findings=[dict(id=f"A{i}F1",statement="支持原方向")]))
        self.t=t=dict(id="T",intent="revise_candidates",role="职业匹配",origin="协作返回",feedback_return=True,
                      basis_refs=["A1","A2"],status="pending",question="是否需要调整",reason="行业核实")
        c.tasks["T"]=t
        self.row=dict(id="T",decision="adopt",prior=["A1F1"],incoming=["A2F1"],reason="原范围已考虑",reopen="要求变化")
        self.m=SimpleNamespace(delivery_enabled=True,ask_bounded=lambda *a:dict(items=[self.row]))

    def check_gate(self):
        with patch("jnit.decision_gate.live",return_value=True):
            return decisions(self.c,self.m,[self.t])

    def test_reuse_is_not_final(self):
        self.assertTrue(self.check_gate())
        self.assertEqual(self.t["status"],"resolved")
        self.assertFalse(getattr(self.c,"goal_review",{}).get("ready"))

    def test_return_must_identify_both_sides(self):
        self.row.update(incoming=["A1F1"])
        self.assertFalse(self.check_gate())
        self.assertEqual(self.t["status"],"pending")

    def test_json_mode_and_rejected_request(self):
        def reject(stage,prompt,*args):
            self.assertIn("json",prompt.lower())
            self.m.calls.append(dict(stage=stage,http_status=400))
            raise RuntimeError("request rejected")
        self.m.ask_bounded=reject
        self.m.calls=[]
        self.assertFalse(self.check_gate())
        self.t["question"]="不同的补查"
        self.assertFalse(self.check_gate())
        self.assertEqual(len(self.m.calls),1)
        self.assertEqual(self.c.decision_log[0]["error"],"HTTP 400")
        self.assertEqual(self.t["status"],"pending")

    def test_context_change_is_protected(self):
        self.t["event"]="E1"
        self.assertFalse(self.check_gate())

    def test_invalidated_source(self):
        with patch("jnit.decision_gate.live",side_effect=lambda g,r:r!="A2F1"):
            self.assertFalse(decisions(self.c,self.m,[self.t]))

    def test_new_missing_dimension(self):
        self.row.update(decision="revise")
        self.assertFalse(self.check_gate())

    def test_goal_alone_cannot_close(self):
        self.c.tasks.clear()
        for state in ("answered","bounded"):
            self.c.review_signature=None
            row=dict(id="Q",question="方向",status=state,basis_refs=["USER_GOAL"],reason="暂时不查")
            with patch("jnit.problem_loop.workflow_ask",return_value=dict(ready=True,checks=[row],tasks=[])):
                review_goal(self.c,None)
            self.assertFalse(self.c.goal_review["ready"])

    def test_calendar_and_completed_tasks(self):
        def item(k):
            return dict(id=k,name=k,minutes=[40,410,35,15],gate="回归通过",output="代码")
        p=dict(reviews=[dict(verdict="材料通过",task="x",quote="通过")],shared=[item("x")],pick=0,
               routes=[dict(tasks=[item("y")])],budget=budget("三周，每周8小时"),
               milestones=[dict(stage="本科阶段",result="演示",switch="复盘")])
        synchronize(p)
        self.assertEqual(p["ledger"]["total"],620)
        self.assertTrue(p["ledger"]["feasible"])
        p["routes"][0]["tasks"][0]["name"]="阶段一（第1–2周）构建"
        p["budget"]=budget("三周，每周5小时")
        synchronize(p)
        self.assertEqual(p["ledger"]["tasks"],[dict(id="y",start=1,end=3,minutes=500)])
        self.assertEqual(len(p["milestones"]),2)
        self.assertEqual(p["milestones"][0]["stage"],"第1–3周 · 阶段一构建")
        self.assertEqual(p["milestones"][-1]["stage"],"本科阶段")
        p["routes"][0]["cost"]["schedule"][0]["parts"][0]["id"]="x"
        with self.assertRaises(ValueError):validate(p)

    def test_stale_recommendations_do_not_override_ledger(self):
        from jnit.plan_ledger import contradicts
        p=dict(reviews=[],shared=[],pick=0,budget=budget("六周每周四小时"),
               routes=[dict(name="演示",original_name="应用开发",tasks=[dict(id="X",name="构建",output="应用",gate="运行",minutes=[60,300,0,0])]),
                       dict(name="数据分析",tasks=[])],revision_note="第1–4周直接改为数据分析主线。")
        synchronize(p)
        self.assertNotIn("revision_note",p)
        self.assertTrue(contradicts(p,"改为数据分析主线"))
        self.assertTrue(contradicts(p,"第1–4周完成构建"))
        self.assertTrue(contradicts(p,"每周最多8小时"))
        self.assertFalse(contradicts(p,"第1–2周完成构建。如果更喜欢统计则改为数据分析主线。"))

    def test_existing_callback_absorbs_review_without_losing_scope(self):
        from jnit.agenda_memory import fold_return
        proposal=dict(intent="revise_candidates",question="核对在途回传T，补充切换条件",basis_refs=["A2F1"])
        self.assertIsNone(fold_return(self.c,dict(proposal,question="核对在途回传T2")))
        self.assertIsNone(fold_return(self.c,dict(proposal,search_constraints={"location":"新城市"})))
        self.assertIs(fold_return(self.c,proposal),self.t)
        self.assertIn("补充切换条件",self.t["question"])
        self.assertIn("A2F1",self.t["basis_refs"])
        self.assertEqual(len(self.c.tasks),1)
