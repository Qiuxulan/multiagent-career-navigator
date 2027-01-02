import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock
from jnit.dialog import Room
from jnit.routing import resolve
from jnit.study_time import budget
from jnit.plan_edits import commit
from jnit.agenda_memory import revision_key
from jnit.influence import capture, outlook_context
from jnit.learning_catalog import targets


class Conditions(unittest.TestCase):
    def route(self, text, **extra):
        room=Room("六周每周八小时")
        room.items["constraints"]=dict(question="何时可以到岗？",role="职业匹配",status="open")
        event=room.submit(text,target="职业匹配",key="constraints",intent_router=True)
        model=SimpleNamespace(ask_bounded=Mock(return_value=dict(kind="question",owner="职业匹配",also=[],**extra)))
        return resolve(model,event,room.goal,[])

    def test_dates(self):
        for text in ("两周内就可以到岗，可以连续实习6个月","两周后开始实习","两周内可以入职"):
            route=self.route(text)
            self.assertEqual(route["intents"],["eligibility"])
            self.assertFalse(route["budget_text"])
            self.assertNotIn("weeks",budget(text)["confirmed"])

    def test_mixed(self):
        r=self.route("两周内到岗，只有四周准备，每周六小时",conditions=[
            dict(domain="eligibility",quote="两周内到岗"),dict(domain="preparation",quote="只有四周准备，每周六小时")])
        self.assertEqual(r["intents"],["eligibility","time"])
        self.assertEqual(budget(r["budget_text"])["available"],24)

    def test_model_cannot_invent_a_budget(self):
        r=self.route("三天后到岗",conditions=[dict(domain="preparation",quote="只有两周准备")])
        self.assertNotIn("time",r["intents"])


class Edits(unittest.TestCase):
    def setUp(self):
        self.task=dict(name="数据库事务锁冲突",minutes=[60]*4,output="演示",gate="重启恢复",fail="排障")
        self.p=dict(shared=[dict(id="t",**self.task)],pick=0,reviews=[],version=2,budget=budget("六周每周八小时"),
                    routes=[dict(name="后端",tasks=[dict(id="a",**self.task)])])

    def test_atomic(self):
        initial=deepcopy(self.p)
        result=commit(self.p,dict(changes=[dict(op="remove",id="t",reason="无关"),dict(id="a",minutes=[10])]))
        self.assertTrue(result["failed"])
        self.assertEqual(initial,self.p)
        result=commit(self.p,dict(changes=[dict(op="remove",id="t",reason="无关"),dict(op="add",**self.task)]))
        self.assertFalse(result["failed"])
        self.assertFalse(self.p["shared"])
        self.assertEqual(len(self.p["routes"][0]["tasks"]),2)

    def test_locked(self):
        self.p["reviews"]=[dict(task="a",verdict="材料通过",quote="通过")]
        self.assertTrue(commit(self.p,dict(changes=[dict(id="a",op="remove",reason="旧")]))["failed"])
        self.assertFalse(commit(self.p,dict(rebuild=[self.task]))["failed"])
        self.assertEqual(self.p["routes"][0]["tasks"][0]["id"],"a")

    def test_progress(self):
        c=SimpleNamespace(context={},artifacts=[dict(learning=self.p)])
        def key(text):
            return revision_key(c,dict(intent="revise_path",question=text),[dict(id="Q",status="open")])
        old=key("修改方案")
        self.p["version"]+=1
        self.assertEqual(old,key("请核对最新时间并调整"))
        self.p["budget"]=budget("四周每周八小时")
        self.assertNotEqual(old,key("修改方案"))

    def test_topics(self):
        self.p["skills"]=[dict(name="深度学习",state="补练")]
        commit(self.p,dict(changes=[]))
        self.assertEqual(set(x[0] for x in targets(self.p,[],"")),{"数据库事务","存储引擎"})

    def test_evidence(self):
        art=dict(role="行业分析")
        rows=[dict(id="F",statement="原文",state="supported")]
        capture(art,rows,[],dict(impacts=[dict(ref=k,owner="职业匹配",effect="影响排序") for k in ["假编号","F"]]))
        self.assertEqual([x["ref"]for x in art["impacts"]],["F"])

    def test_outlook_requires_current_sources_and_opinions(self):
        graph=SimpleNamespace(nodes={k:dict(kind="judgment",state="supported") for k in ("F1","F2")},
                              trace=lambda ref:[ref])
        art=dict(id="A",outlook=dict(advice="评估影响",refs=["S"],opinions=["Z"]),
                 findings=[dict(id=k,state="supported",statement=v,evidence_refs=[v])
                           for k,v in (("F1","S"),("F2","Z"))])
        c=SimpleNamespace(artifacts=[art],graph=graph)
        self.assertEqual(outlook_context(c)["evidence"],{"F1":"S","F2":"Z"})
        self.assertNotIn("responses",art)
        graph.nodes["F2"]["held"]=True
        self.assertEqual(outlook_context(c),{})
        graph.nodes["F2"]["held"]=False
        art["branch"]=True
        self.assertEqual(outlook_context(c),{})

    def test_route_focus(self):
        task=dict(id="x", name="MySQL事务", gate="通过pytest", output="记录")
        cache=dict(id="y", name="Redis幂等", gate="通过pytest",output="记录")
        plan=dict(pick=0,shared=[],skills=[dict(name="Python",state="补练")],
                  routes=[dict(name="MySQL与Redis",tasks=[task,cache],
                               cost=dict(schedule=[dict(week=1,parts=[task,cache])]))])
        self.assertEqual({x[0] for x in targets(plan,[],"")},{"数据库系统","Redis"})

    def test_removed_resource_not_delivered(self):
        from jnit.delivery_b import evidence
        earlier=dict(role="学习规划",turn=1,artifact=dict(
            sources=[dict(id="S",url="https://example.org/previous")],
            findings=[dict(id="A",statement="旧课",product="L05",evidence_refs=["S"])]))
        current=dict(role="学习规划",turn=2,artifact=dict(
            learning=dict(routes=[{}],resources=[]),
            findings=[dict(id="B",statement="修订安排",product="L03")]))
        rows,sources,_=evidence([earlier,current],{})
        self.assertEqual([r["id"] for r in rows["学习规划"]],["B"])
        self.assertNotIn("S",sources)
