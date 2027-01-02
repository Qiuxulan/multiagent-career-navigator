from unittest import TestCase
from unittest.mock import patch
from jnit.cooperation import Collaboration
from jnit.problem_loop import review_goal


class RequestRecoveryTests(TestCase):
    def test_return_can_be_fulfilled_by_later_grounded_owner_reply(self):
        from types import SimpleNamespace
        from jnit.problem_loop import resolve_answered_returns
        for correct in (True,False):
            task=dict(status="pending",role="职业匹配",feedback_return=True,returned_task="probe")
            returned=dict(id="A2",role="行业分析",findings=[dict(id="A2F1")])
            reply=dict(id="A3",role="职业匹配" if correct else "学习规划",reconciled=True,
                       findings=[dict(id="A3F1",evidence_refs=["A2F1"])])
            c=SimpleNamespace(tasks=dict(reply=task,probe=dict(artifact_id="A2")),artifacts=[returned,reply],graph=None)
            with patch("jnit.problem_loop.live",return_value=True):
                resolve_answered_returns(c,[dict(id="reply",basis_refs=["A3F1"],reason="已经回应返回依据")])
            self.assertEqual(task["status"],"resolved" if correct else "pending")

    def source(self):
        c=Collaboration("比较方向和学习投入")
        c.refs.add("A1")
        c.artifacts.append(dict(id="A1",role="学习规划",intent="compare_paths",status="done",findings=[]))
        return c

    def test_action_alias_and_reason_only_preserve_callback(self):
        c=self.source()
        t=c.add(dict(action="verify_job_evidence",role="职业匹配",reason="补查岗位门槛；不同要求会改变先修安排"),"A1")
        self.assertEqual(t["intent"],"verify_job_evidence")
        self.assertEqual(t["return_requests"][0]["role"],"学习规划")
        self.assertFalse(c.request_issues)
        t["status"]="done";c.refs.add("A2")
        c.return_results(t,dict(id="A2"))
        self.assertTrue(any(t.get("feedback_return") and t["role"]=="学习规划" for t in c.tasks.values()))

    def test_unknown_action_remains_open_and_prevents_completion(self):
        c=self.source()
        self.assertIsNone(c.add(dict(action="unknown",reason="核查新条件"),"A1"))
        value=dict(ready=True,checks=[dict(id="Q1",question="选择方向",status="answered",basis_refs=["A1"])],tasks=[])
        with patch("jnit.problem_loop.workflow_ask",return_value=value):review_goal(c,None)
        self.assertFalse(c.goal_review["ready"])
        self.assertTrue(c.request_issues)
        self.assertFalse(any(t["intent"]=="finalize_recommendation" for t in c.tasks.values()))

    def test_repair_enqueues_real_work_before_synthesis(self):
        c=self.source();c.add(dict(action="unknown",reason="核查门槛"),"A1")
        value=dict(ready=True,checks=[dict(id="Q1",question="选择方向",status="answered",basis_refs=["A1"])],tasks=[],request_resolutions=[dict(id="R1",decision="retry",reason="转为岗位核查",request=dict(intent="verify_job_evidence",question="核查岗位资格",reason="影响方案",basis_refs=["A1"]))])
        with patch("jnit.problem_loop.workflow_ask",return_value=value):review_goal(c,None)
        self.assertEqual(c.request_issues[0]["status"],"recovered")
        self.assertFalse(c.goal_review["ready"])
        self.assertTrue(any(t["intent"]=="verify_job_evidence" for t in c.tasks.values()))

    def test_close_requires_reason_and_real_reference(self):
        c=self.source();c.add(dict(action="unknown",reason="核查门槛"),"A1")
        value=dict(ready=True,checks=[dict(id="Q1",question="方向",status="answered",basis_refs=["A1"])],tasks=[],request_resolutions=[dict(id="R1",decision="close",reason="已回答",basis_refs=["MISSING"])])
        with patch("jnit.problem_loop.workflow_ask",return_value=value):review_goal(c,None)
        self.assertEqual(c.request_issues[0]["status"],"open")

    def test_blocking_gap_cannot_be_deferred_as_optional(self):
        c=self.source()
        task=c.add(dict(intent="verify_premise",question="核查影响排序的行业前提",reason="答案会改变排序",trigger="blocking_gap",basis_refs=["A1"]),"A1")
        value=dict(ready=True,checks=[dict(id="Q1",question="方向",status="answered",basis_refs=["A1"])],tasks=[],defer=[dict(id=task["id"],reason="当作背景信息")])
        with patch("jnit.problem_loop.workflow_ask",return_value=value):review_goal(c,None,interim=True)
        self.assertEqual(task["status"],"pending")
        self.assertFalse(c.goal_review["ready"])

    def test_resume_passes_prior_plan_to_actor_without_separate_context(self):
        from types import SimpleNamespace
        from jnit.scheduler import run
        from jnit.agents import Reply
        from jnit.learning import latest
        from tests.test_learning import plan
        previous=dict(turn=1,role="学习规划",answer="已有计划",artifact=dict(learning=plan()))
        seen=[]
        def actor(model,role,task,history,**kwargs):
            seen.append(latest(history))
            return Reply("保留已有计划",artifact=dict(status="done",findings=[]))
        with patch("jnit.scheduler.invoke",side_effect=actor):
            run(SimpleNamespace(calls=[]),"继续",role="个人分析",prior=[previous],max_turns=1)
        self.assertEqual(seen,[previous["artifact"]["learning"]])
