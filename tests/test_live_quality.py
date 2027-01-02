import unittest
from types import SimpleNamespace
from jnit.plan_ledger import reconcile_text, scope_change
from jnit.learning_catalog import targets
from jnit.job_stage import listing
from jnit.decision_gate import merge_probe
from jnit.action_report import positions


def example(hours):
    task=dict(name="校验",id="a",minutes=[0,hours*60,0,0])
    route=dict(name="方向",tasks=[task],cost=dict(hours=hours+2,buffer_minutes=120,net_minutes=hours*60))
    return dict(pick=0,routes=[route],reviews=[],shared=[],ledger=dict(total=(hours+2)*60,tasks=[dict(start=1,end=3)]))


class LiveQuality(unittest.TestCase):
    def test_rounding_units(self):
        for text in ("留2分钟缓冲","缓冲为2分钟","缓冲120分钟"):
            self.assertNotIn("2分钟",reconcile_text(example(9),text))
        self.assertEqual(reconcile_text(example(9),"每周预留10分钟缓冲"),"每周预留10分钟缓冲")
        self.assertEqual(reconcile_text(example(9),"第1至3周",report=True),"第1至3周")
        self.assertNotIn("第3至5周",reconcile_text(example(9),"第3至5周后",report=True))

    def test_budget_including_buffer_is_not_the_buffer(self):
        p=example(10)
        scope_change(example(6),p)
        self.assertEqual(reconcile_text(p,"原计划含缓冲2小时，调整后含缓冲2小时，缓冲2分钟"),
                         "原计划含缓冲8小时，调整后含缓冲12小时，缓冲2小时")
        self.assertEqual(reconcile_text(p,"含缓冲合计12小时，含缓冲需12小时"),"含缓冲合计12小时，含缓冲需12小时")
        self.assertEqual(reconcile_text(example(5),"原计划含缓冲10小时，含缓冲7小时"),
                         "原计划含缓冲10小时，含缓冲7小时")

    def test_delta(self):
        p=example(10)
        scope_change(example(6),p)
        self.assertEqual(p["scope_delta"]["resized"][0]["before"],360)
        self.assertIn("8小时调整至12小时",p["changes"][0])

    def test_specific_skills(self):
        p=example(6)
        r=p["routes"][0]
        p["skills"]=[dict(name="SQL",state="补练")]
        r["tasks"][0].update(name="SQLite 事务隔离",gate="pytest 单元测试")
        r["cost"]["schedule"]=[dict(week=1,parts=[dict(id="a")])]
        self.assertEqual({k for k,_,_ in targets(p,[],"")},{"数据库事务","自动化测试"})

    def test_job_source(self):
        self.assertTrue(listing("https://example.org/jobs?keywords=dev"))
        self.assertFalse(listing("https://example.org/position/detail?jobUnionId=123"))
        source=dict(product="J01",id="S",url="https://example.org/position/123/detail",title="实习生",origin_verified=True,verification="已核")
        a=dict(sources=[source],findings=[dict(id="F",quote="职责",evidence_refs=["S"])])
        turns=[dict(role="职业匹配",artifact=a,turn=1)]
        refs={"职业匹配":[dict(id="F")]}
        self.assertNotEqual(positions(turns,refs)[0]["status"],"可优先投")
        source["closure"]="停招"
        self.assertEqual(positions(turns,refs),[])

    def test_merge_personal_probes(self):
        def task(i):
            return dict(status="pending",id=i,role="个人分析",intent="verify_skill",question=i,
                        basis_refs=[i],origin=i,return_requests=[dict(artifact=i)])
        x,y=task("A1"),task("A2")
        c=SimpleNamespace(tasks=dict(x=x,y=y),proposals=[],artifacts=[])
        self.assertFalse(merge_probe(c,dict(y,event="更正"),x,"同一资料"))
        self.assertTrue(merge_probe(c,y,x,"同一资料"))
        self.assertIn("A2",x["question"])
        self.assertEqual(len(x["return_requests"]),2)
        self.assertEqual(y["status"],"replaced")

    def test_multilingual_topic(self):
        from jnit.learning_catalog import topics
        self.assertIn("RAG",topics("中文RAG拒答判定"))
        self.assertNotIn("RAG",topics("storage"))

    def test_repo_evidence_visible(self):
        from jnit.learning_catalog import repositories
        row=dict(full_name="owner/model",html_url="https://github.com/owner/model",
                 description="Neural networks "*40+"retrieval evaluation examples",stargazers_count=300)
        self.assertFalse(list(repositories([row],"检索评测")))
        row["description"]="RAG evaluation toolkit with quality metrics and datasets"
        self.assertTrue(list(repositories([row],"检索评测")))

    def test_boundary_receipt(self):
        from threading import RLock
        from jnit.live import receipt
        from types import SimpleNamespace
        first=dict(id="x",event="user",status="done")
        repair=dict(id="y",event="user",status="partial",op="verify_premise",answer_repair="x",role="行业分析")
        state=SimpleNamespace(tasks=dict(x=first,y=repair),answer_checks=dict(x=dict(answered=True,resolved_by="y"),y=dict(answered=True)))
        event=dict(id="user",actions=[],status="待核实")
        box=SimpleNamespace(lock=RLock(),receipts=[event])
        record=dict(turn=1,answer="核查",artifact=dict(id="a",status="partial",findings=[dict(state="supported",quote="来源")]))
        receipt(state,box,repair,record)
        self.assertEqual(event["status"],"已解释，证据有边界")
        state.answer_checks["y"]["answered"]=False
        receipt(state,box,repair,record)
        self.assertEqual(event["status"],"待核实")
