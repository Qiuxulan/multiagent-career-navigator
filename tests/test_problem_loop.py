from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from jnit.cooperation import Collaboration,P,J,I,L


class ProblemLoopTests(TestCase):
    def source(self):
        c=Collaboration("比较不同方向的长期投入")
        c.refs.add("A1")
        c.artifacts.append(dict(id="A1",role=J,intent="compare_roles",status="done",findings=[]))
        return c

    def request(self,c,intent,question):
        return c.add(dict(intent=intent,question=question,reason="可能改变方向排序",
                          basis_refs=["A1"],trigger="new_finding"),"A1")

    def test_learning_request_is_executable_before_other_roles(self):
        c=self.source()
        t=self.request(c,"compare_paths","两方向的先修与投入有何差异？")
        self.assertEqual(t["role"],L)
        self.assertIn(t,c.eligible())
        self.assertEqual(t["return_requests"][0]["role"],J)

    def test_different_questions_to_same_role_are_not_collapsed(self):
        c=self.source()
        a=self.request(c,"verify_premise","任务自动化会影响哪类职责？")
        b=self.request(c,"verify_premise","企业采用成本有哪些限制？")
        self.assertNotEqual(a["id"],b["id"])
        self.assertEqual(len(c.tasks),2)

    def test_partial_lookup_returns_to_requester_once(self):
        c=self.source()
        t=self.request(c,"verify_premise","哪些变化会影响候选排序？")
        t["status"]="partial"
        c.refs.add("A2")
        result=dict(id="A2",status="partial")
        c.return_results(t,result)
        c.return_results(t,result)
        returned=[v for v in c.tasks.values() if v.get("feedback_return")]
        self.assertEqual(len(returned),1)
        self.assertEqual(returned[0]["role"],J)
        self.assertEqual(returned[0]["basis_refs"],["A1","A2"])

    def test_no_forced_roles_or_learning_plan(self):
        c=self.source()
        c.fill()
        self.assertFalse(c.tasks)
        self.assertEqual(c.ready(),[])
        self.assertFalse(any(t.get("op")=="exchange" for t in c.tasks.values()))

    def test_goal_review_can_finish_without_learning_plan(self):
        c=self.source()
        with patch("jnit.problem_loop.workflow_ask",return_value=dict(ready=True,reason="已回答职责问题",tasks=[])):
            c.review_goal(None)
        self.assertTrue(c.goal_review["ready"])
        self.assertEqual([t["intent"] for t in c.tasks.values()],["finalize_recommendation"])
        self.assertFalse(any(t["role"]==L for t in c.tasks.values()))

    def test_summary_does_not_need_four_roles(self):
        from jnit.council import synthesize
        h={"用户目标":"解释岗位职责","协作状态":{"decision_refs":["A1F1"],"artifacts":[dict(
            id="A1",role=J,intent="check_requirements",findings=[dict(id="A1F1",statement="原文列明接口设计职责",state="supported")])]}}
        dto=dict(findings=[dict(statement="该样本涉及接口设计",evidence_refs=["A1F1"])],limitations=[])
        with patch("jnit.council.workflow_ask",return_value=dto):reply=synthesize(None,h)
        self.assertEqual(reply.artifact["contributors"],[J])
        self.assertEqual(reply.artifact["status"],"done")

    def test_failed_goal_review_does_not_claim_completion(self):
        c=self.source()
        with patch("jnit.problem_loop.workflow_ask",side_effect=RuntimeError("offline")):
            c.review_goal(None)
        self.assertFalse(c.goal_review["ready"])
        self.assertFalse(c.tasks)
