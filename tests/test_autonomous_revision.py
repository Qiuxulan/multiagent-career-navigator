import unittest
from types import SimpleNamespace
from unittest.mock import patch
from jnit.decision_state import apply_budget, ranking
from jnit.delivery_b import audit_response
from jnit.learning import comparable_scope, compute
from jnit.learning_catalog import targets
from jnit.model import structured_result
from jnit.market_sources import public_job_text


class Changes(unittest.TestCase):
    def test_extension_with_contingency_keeps_budget(self):
        from jnit.learning import follow_on_only
        old=dict(budget={"hours":20},routes=[dict(cost={"shortfall":0})],pick=0)
        dispatch=dict(cooperative=True,intent="draft_path")
        def check(text):
            return follow_on_only(old,old["budget"],dispatch,"补充研究生阶段的计划，"+text)
        self.assertTrue(check("说明若切换方向时的分流条件"))
        self.assertFalse(check("现在换方向并且重排近期任务"))
        self.assertFalse(check("若换方向时如何过渡，重做本期安排"))

    def test_match_identity_not_offset(self):
        t=dict(task_id="d",role="r",action="q")
        data=dict(candidates=[t])
        v=dict(t,decision="execute",gain="e",reason="w")
        self.assertTrue(structured_result(v,data,"dispatch.choose"))
        for key in t:
            self.assertFalse(structured_result(dict(v,**{key:"x"}),data,"dispatch.choose"))
        self.assertFalse(structured_result({"index":0},data,"dispatch.choose"))
        self.assertTrue(structured_result(dict(decision="reconsider",reason="missing"),data,"dispatch.choose"))

    def test_reconcile_does_not_require_search_results(self):
        v=dict(answer="保留判断",findings=[dict(statement="保留",evidence_refs=["F"])])
        self.assertTrue(structured_result(v,{},"dispatch.reconcile"))
        self.assertFalse(structured_result(dict(answer=""),{},"dispatch.reconcile"))

    def test_budget(self):
        c=SimpleNamespace(context=dict(horizon="旧值",weekly_hours=14))
        apply_budget(c,dict(weeks=3,weekly=7),"change")
        self.assertEqual((c.context["horizon"],c.context["weekly_hours"]),("3周",7))
        self.assertEqual(c.context["effective_budget"]["available"],21)

    def test_stale_order(self):
        a=dict(ranking=dict(order=["X","Y"],refs=["old"]))
        self.assertFalse(ranking([a],{"new"}))
        self.assertEqual(ranking([a],{"old"}),a["ranking"])

    def test_inherited_reference_repair(self):
        old=dict(id="A",findings=[dict(id="F",statement="之前证据")])
        a=dict(id="B",findings=[dict(id="G",statement="回答",evidence_refs=["F"])])
        c=SimpleNamespace(view=lambda:dict(decision_refs=["F"],artifacts=[old,a]))
        t=dict(id="D",role="职业匹配",question="问题",event="E",op="respond")
        turn=dict(dispatch=t,artifact=a,chat_text="这是回复。")
        model=SimpleNamespace(delivery_enabled=True)
        with patch("jnit.deliverables.publish"),patch("jnit.delivery_b.bounded",side_effect=[
            dict(answered=True,sentences=["这是……"]),dict(answered=True,sentence_ids=["1"],refs=["F"])]):
            audit_response(c,model,turn)
        self.assertTrue(a["binding_repaired"])
        self.assertTrue(c.answer_checks["D"]["answered"])

    def test_alternative_estimated_by_choice(self):
        b=dict(weeks=3,weekly=5,available=15,reserve=20)
        def route(key,m):
            row=dict(id=key,name="SQL聚合",gate="验收",output="数据表",minutes=[60,m,60,0],fail="补测",refs=[])
            return dict(name=key,goal="演示",project="数据",tasks=[row],cost=compute([row],b))
        p=dict(routes=[route("a",120),route("b",1200)],pick=0,shared=[],budget=b,version=1,changes=[],reviews=[])
        model=SimpleNamespace(delivery_enabled=True)
        def ask(stage,*args):
            if stage=="path.review":
                self.assertNotIn("主选目标",args[1])
                self.assertIn("用户目标",args[1])
                return dict(answer="有价值",try_ids=["1"])
            return dict(routes=[dict(deferred="部署",tasks=[dict(name="子集",hours=[1,4,2,1],output="结果",gate="重跑",fail="检查",refs=[])])])
        model.ask_bounded=ask
        comparable_scope(model,p,"比较",{})
        self.assertEqual(p["pick"],0)
        self.assertFalse(p["routes"][1]["cost"]["shortfall"])
        self.assertEqual(p["routes"][1]["original_name"],"b")

    def test_uncertain_ownership(self):
        from jnit.capabilities import upgrade
        from jnit.live import public_answer
        self.assertFalse(upgrade("哪些模块是你独立写的、哪些是团队写的，目前分不清。"))
        self.assertTrue(upgrade("底层模块是你独立完成的。"))
        self.assertEqual(public_answer("需要复现验证。底层模块是你独立完成的。","个人分析",["F"],[]),"需要复现验证。")

    def test_skill_link(self):
        plan=dict(pick=0,shared=[],skills=[dict(state="补练",name="LLM")],routes=[dict(
            tasks=[dict(id="task",name="Schema 校验",gate="异常输入回归",output="结果")],
            cost=dict(schedule=[dict(week=1,parts=[dict(id="task")])]))])
        self.assertEqual(targets(plan,[],"")[0][1]["id"],"task")

    def test_origin_structured_array(self):
        raw='<script type="application/ld+json">{"@type":["JobPosting"],"skills":["SQL","Python"]}</script>'
        self.assertIn("Python",public_job_text(raw))
        self.assertNotIn("Python",public_job_text(raw+raw))
