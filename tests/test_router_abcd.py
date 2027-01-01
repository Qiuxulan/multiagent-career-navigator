"""Network-free invariants for the optional experimental policy."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from jnit.cooperation import Collaboration,P,I,J
from jnit.model import Model
from jnit.trial_policy import review_tools,select_task
from jnit.dialog import Room
from jnit.live import enqueue

def stub(value):
    return SimpleNamespace(experiment_log=[],calls=[],ask_bounded=Mock(return_value=value),
                           select_ready_task=select_task)

class TrialPolicyTests(unittest.TestCase):
    def test_effort(self):
        m=Model.__new__(Model)
        payload=dict(model="deepseek-flash",temperature=0,max_tokens=100)
        for val in ["medium","high"]:
            m.reasoning_effort=val
            event={}
            sent=m._thinking(payload,event,"trial.choose")
            self.assertEqual((sent["reasoning_effort"],event["documented_effort"]),(val,"high"))
            self.assertEqual(sent["thinking"]["type"],"enabled")
        self.assertNotIn("reasoning_effort",payload)

    def test_task_changes(self):
        c=Collaboration("比较两个方向")
        c.opening(P)
        c.add(dict(intent="verify_premise",question="核查影响比较的行业前提",reason="影响方向排序",basis_refs=["USER_GOAL"]),"用户")
        task=next(t for t in c.ready() if t["role"]==I)
        m=stub(dict(id=task["id"],reason="先核行业前提"))
        self.assertEqual(c.choose(m)["role"],I)
        self.assertTrue(m.experiment_log[0]["changed"])

    def test_invalid_selection_falls_back(self):
        c=Collaboration("比较两个方向")
        c.opening(P)
        c.add(dict(intent="verify_premise",question="核查一个行业前提",reason="影响比较",basis_refs=["USER_GOAL"]),"用户")
        m=stub(dict(id="unknown",reason="任意改派"))
        self.assertEqual(c.choose(m)["role"],P)
        self.assertFalse(m.experiment_log[0]["valid"])

    def test_address_has_priority(self):
        c=Collaboration("比较两个方向")
        c.opening(P)
        m=stub({})
        room=Room(c.goal)
        room.submit("你依据什么？", J)
        enqueue(c,room,room.take())
        self.assertEqual(c.choose(m)["role"],J)
        m.ask_bounded.assert_not_called()

    def test_new_task_requires_allowed_tool_and_valid_basis(self):
        for tool,basis,ok in [("read_material","A1",True),("search_jd","A1",False),
                ("read_material","not-found",False),("stop","A1",False)]:
            c=Collaboration("比较两个方向")
            a=dict(id="A1",role=P,intent="profile_overview",status="done",findings=[])
            c.artifacts.append(a)
            c.refs.add("A1")
            m=stub(dict(tool=tool,basis=basis,reason="影响选岗",question="核查代码归属"))
            for _ in range(2):
                review_tools(m,c,dict(artifact=a,turn=1,dispatch=dict(question="核实个人特长")))
            self.assertEqual(len(c.tasks),int(ok))
            m.ask_bounded.assert_called_once()
            if ok:self.assertEqual(next(iter(c.tasks.values()))["intent"],"verify_skill")

    def test_deferred_attempt_has_own_identity(self):
        from jnit.scheduler import run
        from jnit.model import ServiceUnavailable
        from unittest.mock import patch
        model=SimpleNamespace(calls=[])
        session=SimpleNamespace(save=lambda: {})
        with patch("jnit.scheduler.invoke",side_effect=[RuntimeError("defer"),ServiceUnavailable("interrupted")]):
            data=run(model,"比较方向",strategy="dynamic",policy="quality",personal=session)
        a=data["attempts"][0]
        self.assertEqual(a["intent"],"profile_overview")
        self.assertEqual(a["task_id"],data["recoveries"][0]["task_id"])
        self.assertEqual(a["task_id"],data["attempts"][1]["task_id"])
