"""Offline safeguards for adaptive extraction, scope changes and per-route caching."""
from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from jnit.learning import budget, compute, normalize
from jnit.model import Model
from jnit.profile_impact import impact, candidates
from jnit.segments import net_minutes, plan_parts, fit_scope
from tests.test_learning import design


class PlanningTests(TestCase):
    def test_scope_changes_survive_public_schema_and_schedule(self):
        from jsonschema import Draft202012Validator
        from jnit.deliverables import SCHEMAS, learning_data
        from jnit.edition import schedule
        data={"本次预算":budget("4周每周2.5小时，预留20%")}
        original=design()
        original["shared"][0]["hours"]=[0,1,1,0]
        reduced=dict(original["routes"][0]["tasks"][0],output="接口样例与异常日志")
        smaller=dict(routes=[dict(tasks=[reduced],deferred="延后第二组数据验证")])
        ask=Mock(side_effect=[original,smaller,smaller])
        result=normalize(plan_parts(ask,"",data,data),data,data["本次预算"])
        report=learning_data(dict(learning=result),[])
        Draft202012Validator(json.loads((SCHEMAS/"learning.schema.json").read_text("utf8"))).validate(report)
        final=schedule(report,"后端")
        self.assertTrue(final["valid"])
        self.assertEqual(final["originalMinutes"],600)
        self.assertEqual(final["deferred"],["延后第二组数据验证"])
        self.assertEqual(schedule({"budget":None},"后端"),{})

    def test_ceiling_inverts_reserve_in_minutes(self):
        for weekly in (2, 5.5, 6, 7, 8):
            for reserve in (0, 15, 20, 100):
                limits=budget(f"4周每周{weekly}小时，预留{reserve}%")
                cap=net_minutes(limits)
                def price(n):
                    return compute([dict(id="T", minutes=[0,n,0,0])], limits)
                self.assertEqual(price(cap)["shortfall"],0)
                self.assertGreater(price(cap+1)["shortfall"],0)

    def test_changed_scope_required_for_smaller_estimate(self):
        source=design()["routes"][0]["tasks"]
        proposal=[dict(source[0],hours=[0,1,1,0])]
        ask=Mock(return_value=dict(routes=[dict(tasks=proposal,deferred="推迟批量样例")]))
        self.assertIs(fit_scope(ask,{},source,180,{}),source)
        proposal[0]["output"]="一个可运行的接口样例与异常日志"
        section={}
        self.assertEqual(fit_scope(ask,{},source,180,section),proposal)
        self.assertEqual(section["original_minutes"],480)
        proposal[0]["hours"]=[0,1,0,0]
        self.assertIs(fit_scope(ask,{},source,180,{}),source)

    def test_only_changed_skill_rebuilds_its_route(self):
        limits=budget("四周每周六小时")
        data={"本次预算":limits,"画像条目":{"A00F1":"Python","A00F2":"SQL"}}
        source=design()
        outline=deepcopy(source)
        for n,r in enumerate(outline["routes"],1):
            r["profile_refs"]=[f"A00F{n}"]
            r["tasks"]=[]
        items={f"A00F{n}":dict(text=name,item_id=str(n)) for n,name in enumerate(["Python","SQL"],1)}
        snapshots=[dict(item_id=v["item_id"],name=v["text"],level="自述",basis=v["text"]) for v in items.values()]
        requests=[]
        def ask(prompt, val, short):
            if "方向" not in val:return outline
            requests.append(val)
            return dict(routes=[dict(tasks=source["routes"][0]["tasks"])])
        def run(prior):
            return normalize(plan_parts(ask,"",data,data,incremental=(items,prior)),data,limits)
        p=run([])
        self.assertEqual(requests[0]["可用净分钟"],net_minutes(limits)-240)
        self.assertNotIn("SQL",str(requests[0]["相关画像"]))
        self.assertEqual(len(requests),2)
        old=dict(profile_snapshot=dict(items=snapshots),coordination=dict(artifacts=[dict(learning=p)]))
        new=deepcopy(old["profile_snapshot"])
        new["items"][0]["basis"]="仅编写 Python 测试"
        delta=impact(old,new)
        self.assertEqual(delta["fields"],{"1":["basis"]})
        self.assertEqual(delta["replan"],["后端"])
        self.assertEqual(delta["check"],["算法"])
        items["A00F1"]["text"]=new["items"][0]["basis"]
        requests.clear()
        prior=candidates(old,delta)
        second=run(prior)
        self.assertEqual([r["方向"]["name"] for r in requests],["后端"])
        self.assertTrue(second["routes"][1]["dependencies"]["reused"])
        self.assertEqual(second["routes"][1]["tasks"],p["routes"][1]["tasks"])
        requests.clear()
        data["本次预算"]=budget("四周每周五小时")
        run(prior)
        self.assertEqual(len(requests),2)
        self.assertNotIn("dependencies",outline["routes"][0])


class ReasoningTests(TestCase):
    @patch("jnit.model.requests.post")
    def test_local_only_query_and_peer_probe_use_full_reasoning(self,post):
        from jnit.site_search import make_plan
        m=self.model()
        public=dict(item="J05",group="科技招聘",terms=["数据工程","SQL"])
        post.side_effect=[self.result({"queries":[dict(public,item="J08")]}),
                          self.result({"queries":[public]}),self.result({"queries":[public]})]
        for dispatch in (None,dict(peer_probe=True,intent="verify_job_evidence",id="D1",role="职业匹配")):
            _,queries=make_plan(m,"职业匹配","查证数据工程岗位的技能要求",{},dispatch)
            self.assertEqual(queries[0]["product"],"J05")
        self.assertEqual([e["reasoning_effort"] for e in m.calls],["disabled","high","high"])
        self.assertEqual(m.calls[0]["retry"],"coverage")

    def model(self):
        m=Model.__new__(Model)
        m.name,m.key,m.url,m.calls,m.adaptive_reasoning="deepseek-flash","test","https://example.org",[],True
        return m

    @staticmethod
    def result(data):
        res=Mock(ok=True,status_code=200)
        res.json.return_value={"choices":[dict(finish_reason="stop",message={"content":json.dumps(data)})]}
        return res

    @patch("jnit.model.requests.post")
    def test_fast_pass_falls_back_to_full_input_on_ungrounded_quote(self,post):
        data={"检索结果":[dict(id="doc",text="Sample task with SQL window functions")]}
        row=dict(id="doc",quote="SQL window functions",chapter="SQL",use="练习")
        post.side_effect=[self.result(dict(resources=[dict(row,quote="invention")])),
                          self.result(dict(resources=[row]))]
        m=self.model()
        got=m.ask_bounded("path.resources","sys",data,{})
        self.assertEqual(got["resources"],[row])
        self.assertEqual([e["reasoning_effort"] for e in m.calls],["disabled","high"])
        self.assertEqual(m.calls[0]["retry"],"coverage")
        self.assertEqual(*[c.kwargs["json"]["messages"] for c in post.call_args_list])

    @patch("jnit.model.requests.post")
    def test_first_evidence_batch_and_all_opinions_keep_reasoning(self,post):
        m=self.model()
        post.return_value=self.result({"artifact":{}})
        m.ask_research("report","sys",{"检索结果":[]})
        m.ask_bounded("council.个人分析","sys",{}, {})
        self.assertEqual([e["reasoning_effort"] for e in m.calls],["high","high"])
