"""Network-free replay of the failure modes of a long discussion."""
import json
import unittest
from unittest.mock import Mock, patch

from jnit.agents import invoke, Reply
from jnit.context_budget import learning_input, size
from jnit.coordinator import Coordinator
from jnit.model import Model, IncompleteOutput, ServiceUnavailable
from jnit.scheduler import run
from jnit.cancellation import RunStopped
from tests.test_learning import design


def model_stub():
    m = Model.__new__(Model)
    m.key, m.name, m.url, m.calls = "test", "deepseek-flash", "https://example.org", []
    return m


def response(finish="stop", body=None):
    r = Mock(ok=True, status_code=200)
    r.json.return_value = {"choices": [{"finish_reason": finish, "message": {
        "content": json.dumps(body) if body is not None else '{"answer":'}}]}
    return r


def long_history():
    artifacts = []
    for i in range(28):
        artifacts.append(dict(id=f"A{i}",task_id=f"D{i}",role="职业匹配",status="done",
            intent="compare_roles", unresolved=["需要核实"*30], sources=[dict(id=f"D{i}S1",text="RAW"*5000)],
            search_trace={"raw": "RAW"*5000},
            findings=[dict(id=f"A{i}F{j}", evidence_refs=[f"C{i}_{j}"], statement="接口能力"*60,
                           state="tentative") for j in range(10)]))
    artifacts[0]["findings"][0]["state"]="superseded"
    return {"用户目标":"准备实习", "已有发言":[{"role":"职业匹配", "answer":"摘要"*2000}] * 20,
            "协作状态":{"artifacts":artifacts},
            "调度指令":{"id":"D9", "intent":"draft_path", "basis_refs":["C0_9"]}}


def proposal(name, priority="initial_question", deps=None):
    return {"intent":name,"trigger":priority,"reason":"确定优先级","question":name,
            "basis_refs":["USER_GOAL"],"depends_on":deps or []}


def answer(*proposals):
    return Reply("本次结论",artifact={"status":"done","findings":[dict(statement="待核",
                 evidence_refs=["USER_GOAL"],state="assumed")]}, dispatch_proposals=list(proposals))


class BudgetTests(unittest.TestCase):
    def test_context_is_bounded_and_keeps_old_evidence(self):
        h=long_history()
        for reduced in (False,True):
            result=learning_input("项目计划",h,h["调度指令"],reduced=reduced)
            self.assertLess(size(result), 4600 if reduced else 8100)
            self.assertIn("C0_9",str(result["上游依据"]))
            self.assertNotIn("RAW",str(result))
            self.assertNotIn("superseded",str(result))
        self.assertIn("RAW",str(h["协作状态"]["artifacts"][0]))

    @patch("jnit.model.requests.post")
    def test_retry_smaller_after_truncation(self, post):
        post.side_effect=[response("length"), response(body=design())]
        m=model_stub()
        h=long_history()
        reply=invoke(m,"学习规划","补工程",h,dispatch=h["调度指令"])
        self.assertIn("L08",reply.answer)
        self.assertEqual([c["finish_reason"] for c in m.calls],["length","stop"])
        self.assertGreater(m.calls[0]["input_chars"],m.calls[1]["input_chars"])
        for c in post.call_args_list:
            self.assertEqual(c.kwargs["json"]["thinking"], {"type":"enabled"})
            self.assertNotIn("RAW",str(c.kwargs["json"]))

    @patch("jnit.model.requests.post")
    def test_invalid_then_truncated_stops(self, post):
        post.side_effect=[response(body={}),response("length",{"answer":"残文"})]
        with self.assertRaises(IncompleteOutput):
            invoke(model_stub(),"学习规划","拟定计划",{})
        self.assertEqual(post.call_count,2)

    @patch("jnit.model.requests.post")
    def test_learning_search_is_bounded(self, post):
        m=model_stub()
        m.site_settings={"学习规划":["example.org"]}
        m.search_sites=lambda q:[dict(url=f"https://example.org/{q.split()[0]}/{i}",title=q.split()[0],
                                      content=str(i)+q.split()[0]+"教程"*1800) for i in range(40)]
        post.side_effect=[response(body={"queries":design(True)["queries"]}),response(body={"resources":[]})]
        invoke(m,"学习规划","找课",{})
        rows=json.loads(post.call_args.kwargs["json"]["messages"][1]["content"])["检索结果"]
        self.assertLessEqual(len(rows),6)
        self.assertLess(size(rows),9200)
        self.assertEqual({p["title"] for p in rows},{"Python","Docker"})
        self.assertFalse(any("url" in p for p in rows))

    @patch("jnit.model.requests.post")
    def test_choice_does_not_repeat_raw_material(self,post):
        post.return_value=response(body={"index":1,"reason":"需要分支二"})
        co=Coordinator("实习")
        co.artifacts=long_history()["协作状态"]["artifacts"]
        co.add(proposal("compare_roles"),"用户")
        co.add(proposal("compare_paths"),"用户")
        m=model_stub()
        self.assertEqual(co.choose(m)["intent"],"compare_paths")
        self.assertLess(m.calls[0]["input_chars"],4200)
        self.assertEqual(m.calls[0]["stage"],"dispatch.choose")


class RecoveryTests(unittest.TestCase):
    def test_default_session_can_finish_beyond_legacy_limits(self):
        def replay(**kwargs):
            co = Mock(graph=None, tasks={}, context={}, failures=[], stop_reason='')
            agenda = [dict(id=str(i), role="个人分析", question=str(i), intent="verify_skill",
                           reason="检验剩余问题") for i in range(43)]
            co.choose.side_effect = agenda + [None, None]
            co.ingest.side_effect = lambda task, reply, number: reply.artifact
            co.completion_gaps.return_value = []
            co.replenish.return_value = True
            co.export.return_value = dict(failures=[])
            with patch('jnit.scheduler.Coordinator', return_value=co), \
                    patch('jnit.scheduler.invoke', side_effect=lambda *a, **kw: answer()), \
                    patch('jnit.scheduler.assemble', return_value={}):
                return run(model_stub(), '多项独立核查', personal=Mock(), **kwargs)
        result = replay()
        self.assertEqual((len(result["turns"]), result["status"]), (43, "completed"))
        self.assertEqual(len(replay(max_turns=3)["turns"]), 3)

    def replay(self, permanent):
        order=[]
        class Planner:
            calls=[]
            def ask(self,*args):
                return {"index":0,"ready_to_finish":False}
        def fake(m,role,task,history,personal,dispatch):
            order.append(role)
            if role=="个人分析":
                return answer(proposal("draft_path","blocking_gap"),proposal("verify_premise"))
            if role=="学习规划" and (permanent or not dispatch.get("failure_count")):
                raise IncompleteOutput("截断")
            return answer()
        with patch("jnit.scheduler.invoke",side_effect=fake):
            result=run(Planner(),"实习",personal=Mock(),max_turns=6,min_handoffs=0)
        self.assertEqual(order,["个人分析","学习规划","行业分析","学习规划"])
        self.assertEqual([t["turn"] for t in result["turns"]],list(range(1,len(result["turns"])+1)))
        self.assertNotEqual(result["status"],"completed")
        return result

    def test_defer_and_resume(self):
        result=self.replay(False)
        self.assertEqual(result["coordination"]["completed_handoffs"],2)
        self.assertEqual(result["turns"][0]["initial_next_dispatch"]["role"],"学习规划")
        self.assertEqual(result["turns"][0]["next_role"],"行业分析")
        self.assertEqual(result["recoveries"][0]["outcome"],"recovered")
        self.assertEqual(result["recoveries"][0]["recovered_turn"],3)
        self.assertEqual(result["coordination"]["decisions"][-2]["method"],"recovery")

    def test_exhaustion_preserves_other_work(self):
        result=self.replay(True)
        self.assertEqual(result["status"],"needs_revision")
        self.assertEqual(result["coordination"]["completed_handoffs"],1)
        self.assertFalse(result["turns"][-1]["next_role"])
        self.assertEqual(len(result["coordination"]["artifacts"]),2)
        self.assertIn("存在执行失败或待恢复的任务",result["coordination"]["completion_gaps"])
        self.assertEqual(result["recoveries"][-1]["outcome"],"failed")

    def test_service_and_cancel_do_not_keep_retrying(self):
        with patch("jnit.scheduler.invoke", side_effect=ServiceUnavailable("HTTP 402")) as inv:
            result=run(Mock(calls=[]),"职业",personal=Mock())
            self.assertEqual(result["status"],"error")
            self.assertEqual(inv.call_count,1)
        with patch("jnit.scheduler.invoke", side_effect=RunStopped):
            with self.assertRaises(RunStopped):
                run(Mock(calls=[]),"停止",personal=Mock())

    def test_failed_prerequisite_does_not_unlock_children(self):
        co=Coordinator("实习")
        first=co.opening("个人分析")
        child=co.add(proposal("draft_path",deps=[first["id"]]),"用户")
        co.record_failure(first, ValueError("输出异常"),retry=False)
        self.assertIsNone(co.choose(Mock()))
        self.assertEqual(child["status"],"pending")
