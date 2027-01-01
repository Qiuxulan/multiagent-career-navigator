"""Verify the experiment contract without consuming model or search credits."""
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch, Mock

from scripts.compare_strategies import one, reports, summarize


class ComparisonTests(TestCase):
    def test_both_arms_receive_equal_budget_and_same_booking_event(self):
        args=SimpleNamespace(max_turns=20,token_limit=10000)
        observed=[]

        def execute(model,goal,**kwargs):
            box=kwargs["inbox"]
            hook=kwargs["after_artifact"]
            turn=dict(role="学习规划",artifact=dict(learning={"test":True}))
            hook(None,box,turn)
            hook(None,box,turn)
            events=box.take()
            self.assertEqual(len(events),1)
            self.assertIn("5小时",events[0]["text"])
            observed.append((kwargs["strategy"],kwargs["max_turns"],kwargs["token_limit"],kwargs["min_handoffs"]))
            return dict(status="completed",turns=[],coordination={},metrics={})

        with tempfile.TemporaryDirectory() as tmp, patch("scripts.compare_strategies.Model"), patch("scripts.compare_strategies.run",execute):
            for strategy in ("dynamic","fixed"):
                row=one("booking",1,strategy,args,Path(tmp))
                self.assertEqual(row["event"],"约束变更")
        self.assertEqual(observed,[("dynamic",20,10000,0),("fixed",20,10000,0)])

    def test_missing_evidence_is_not_scored_as_published(self):
        row=summarize("search",1,"fixed",dict(status="needs_revision",turns=[]),"")
        self.assertFalse(row["published"])
        self.assertEqual(row["cited_judgments"],0)
        self.assertEqual(row["event"],"")
        with tempfile.TemporaryDirectory() as tmp:
            reports(Path(tmp),[row])
            self.assertIn("needs_revision",(Path(tmp)/"summary.csv").read_text("utf-8-sig"))

    def test_error_injection_is_identical_and_once_per_arm(self):
        args=SimpleNamespace(max_turns=20,token_limit=10000)
        def execute(model,goal,**kwargs):
            coordinator=Mock()
            hook=kwargs["after_artifact"]
            hook(coordinator,kwargs["inbox"],dict(role="职业匹配",artifact={}))
            hook(coordinator,kwargs["inbox"],dict(role="职业匹配",artifact={}))
            coordinator.graph.observe.assert_called_once()
            injected=coordinator.graph.observe.call_args.args[1]
            self.assertIn("虚构",injected["sources"][0]["title"])
            return dict(status="completed")
        with tempfile.TemporaryDirectory() as tmp, patch("scripts.compare_strategies.Model"), patch("scripts.compare_strategies.run",execute):
            for strategy in ("dynamic","fixed"):
                self.assertEqual(one("search",1,strategy,args,Path(tmp))["event"],"错误注入")
