"""Request wiring, public routing and time parsing regression checks."""
import json
import unittest
from unittest.mock import Mock, patch

from jnit.dialog import Room, classify
from jnit.learning import budget
from jnit.model import Model
from jnit.routing import resolve
from server import create_app


class IntentControls(unittest.TestCase):
    def model(self):
        m=Model.__new__(Model)
        m.name,m.key,m.url,m.calls,m.intent_router="deepseek-flash","test","https://example.org",[],True
        return m

    @patch("jnit.model.requests.post")
    def test_thinking_budget_and_usage(self, post):
        post.return_value.json.return_value = {
            "choices":[{"message":{"content":"{}", "reasoning_content":"PRIVATE"},"finish_reason":"stop"}],
            "usage":{"total_tokens":100,"completion_tokens_details":{"reasoning_tokens":65}}}
        m=self.model()
        m.ask_bounded("intent.route","sys",{}, {})
        req=post.call_args.kwargs["json"]
        self.assertEqual((req["thinking"],req["reasoning_effort"]),({"type":"enabled"},"high"))
        self.assertNotIn("temperature",req)
        self.assertGreater(req["max_tokens"],180)
        self.assertNotIn("PRIVATE",str(m.calls))
        self.assertEqual(m.calls[0]["reasoning_tokens"],65)
        post.return_value.json.return_value["choices"][0]["message"]["content"]=json.dumps({"artifact":{}})
        m.ask_research("report","s",{})
        self.assertGreater(m.calls[-1]["reasoning_reserve"],8696)
        self.assertEqual(m.calls[-1]["output_budget"],4600)
        m.reasoning_effort="disabled"
        m.ask("sys",{})
        req=post.call_args.kwargs["json"]
        self.assertEqual(req["thinking"],{"type":"disabled"})
        self.assertNotIn("reasoning_effort",req)
        m.name="local-openai"
        m.ask("sys",{})
        self.assertNotIn("thinking",post.call_args.kwargs["json"])

    def test_switch_frozen_per_message(self):
        m=self.model()
        m.ask_bounded=Mock(return_value=dict(kind="lookup",owner="行业分析",also=[],focus=""))
        box=Room("零售")
        first=box.submit("都有哪些商家在用？",intent_router=False)
        second=box.submit("哪家店真的用上了？",intent_router=True)
        self.assertEqual(resolve(m,first,box.goal,[])["mode"],"rules")
        m.ask_bounded.assert_not_called()
        m.intent_router=False
        r=resolve(m,second,box.goal,[])
        self.assertEqual((r["mode"],r["owner"]),("llm","行业分析"))
        self.assertTrue(r["changed"])
        m.ask_bounded.assert_called_once()
        ev=box.submit("我现在是大三本科生，每周能到岗4天。",intent_router=True)
        self.assertEqual(resolve(m,ev,box.goal,[])["mode"],"rules")
        m.ask_bounded.assert_called_once()

    def test_explanation_is_not_exploration(self):
        m=self.model()
        m.ask_bounded=Mock(return_value=dict(kind="explore",owner="职业匹配",also=[],focus=""))
        box=Room("零售")
        route=resolve(m,box.submit("为什么选这个行业？"),box.goal,[])
        self.assertEqual((route["kind"],route["owner"]),("question","行业分析"))

    def test_week_index_is_not_available_time(self):
        self.assertEqual(classify("第一周的练习跟后面那个作品是怎么衔接的？"),("question","学习规划"))
        self.assertEqual(budget("第十二周的作品怎样验收？")["confirmed"],[])
        self.assertEqual(budget("一共有4周，第2周每周安排6小时")["weeks"],4)

    def test_api(self):
        client=create_app(self.model).test_client()
        status=client.get("/api/status").get_json()
        self.assertTrue(status["intent_router"])
        self.assertEqual(status["reasoning_effort"],"high")
        self.assertNotIn("key",status)
        bad=client.post("/api/runs",json=dict(start_analysis=True,goal="讨论",intent_router="false"))
        self.assertEqual(bad.status_code,400)
        with patch("server.Thread.start"):
            rid=client.post("/api/runs",json=dict(start_analysis=True,goal="讨论",intent_router=False)).get_json()["id"]
            url="/api/runs/"+rid
            self.assertFalse(client.get(url).get_json()["intent_router"])
            def send(**kw):return client.post(url+"/messages",json=dict(type="public",text="有什么依据？",**kw))
            self.assertEqual(send(intent_router=1).status_code,400)
            self.assertFalse(send().get_json()["intent_router"])
            self.assertTrue(send(intent_router=True).get_json()["intent_router"])
            self.assertFalse(client.get(url).get_json()["intent_router"])

    def test_cooperative_web_validation_has_task_scope(self):
        from jnit.site_search import validate_report
        for role, product in [("职业匹配","J04"),("行业分析","I03")]:
            page=dict(id="S1",url="https://example.org",text="掌握 SQL",title="岗位")
            value={"answer":"掌握 SQL", "artifact":{"status":"done","findings":[
                dict(statement="掌握 SQL", product=product, quote="掌握 SQL",
                     evidence_refs=["S1"],state="supported")]}}
            trace={"queries":[]}
            validate_report(value,[product],[page],trace,{},{"cooperative":True},
                            role=role,task="互联网和国企各找3个岗位")
            self.assertEqual("quota" in trace,role=="职业匹配")
