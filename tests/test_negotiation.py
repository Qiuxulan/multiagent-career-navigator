import unittest
from types import SimpleNamespace
from unittest.mock import patch
from jnit.negotiation import arbitrate,fold_comparisons
from jnit.route_delta import compare_delta,describe
from jnit.market_sources import public_job_text
from jnit.learning_catalog import locate
from jnit.plan_ledger import budget_line,validate
from jnit.learning import compute


def req(name):
    return dict(id=name,origin="A1",intent="compare_paths",status="pending",role="学习规划",
                question=name,reason="evaluate",basis_refs=["A1"],return_requests=[dict(artifact=name)],ready_at=0)


def board(*tasks):
    return SimpleNamespace(tasks={t["id"]:t for t in tasks},proposals=[],artifacts=[],goal="decision",context={})


def prior():
    t=dict(id="A1",name="practice",minutes=[45,90,15,0],gate="check",output="test")
    limits=dict(weeks=4,weekly=6,available=24,reserve=20)
    return dict(shared=[],skills=[dict(name="SQL",state="先测")],pick=0,budget=limits,
                comparison_only=True,version=1,reviews=[],routes=[dict(name="SQL",project="query",
                tasks=[t],cost=compute([t],limits))])


class Negotiation(unittest.TestCase):
    def test_merge_preserves_senders(self):
        x,y=req("x"),req("y")
        self.assertEqual(fold_comparisons(board(x,y),[x,y]),[x])
        self.assertEqual(len(x["return_requests"]),2)
        self.assertIn("y",x["question"])

    def test_no_merge_on_new_scope(self):
        for field in ("branch","event","issue","search_constraints","depends_on"):
            x,y=req("x"),req("y")
            y[field]=["x"]
            self.assertEqual(len(fold_comparisons(board(x,y),[x,y])),2)

    def test_no_forced_switch(self):
        x,y=req("x"),req("y")
        y["ready_at"]=-10
        c=board(x,y)
        for i in (0,1):
            with patch("jnit.negotiation.workflow_ask",return_value={"index":i,"reason":"dependency"}):
                self.assertIs(arbitrate(c,None,[x,y])[0],[x,y][i])
        with patch("jnit.negotiation.workflow_ask",return_value={"index":7}):
            self.assertEqual(arbitrate(c,None,[x,y])[2],"choice_fallback")

    def test_add_preserves_cost(self):
        old=prior()
        added=dict(name="data",project="test",goal="validation",risk="scope",
                   tasks=[dict(name="prepare",hours=[1,1,1,1],output="file",gate="check",fail="retry")])
        with patch("jnit.route_delta.workflow_ask",return_value=dict(mode="add",routes=[added],answer="additional")):
            result=compare_delta(None,old,"compare",{},old["budget"])
        self.assertEqual(result["routes"][0],old["routes"][0])
        self.assertEqual(describe(old,result)["added"],["data"])
        self.assertEqual(len(old["routes"]),1)

    def test_rebuild_is_allowed(self):
        old=prior()
        with patch("jnit.route_delta.workflow_ask",return_value=dict(mode="rebuild",answer="new goal")):
            self.assertIsNone(compare_delta(None,old,"compare",{},old["budget"]))

    def test_budget_from_ledger(self):
        p=prior()
        self.assertIn("24 小时",budget_line(p))
        p["routes"][0]["cost"]["buffer_minutes"]+=1
        with self.assertRaises(ValueError):validate(p)

    def test_parenthetical_buffer_not_total(self):
        from jnit.plan_ledger import reconcile_text
        p=prior()
        p["ledger"]=validate(p)
        p["routes"].append(dict(name="ETL"))
        phrase="SQL需3.5小时（含缓冲1小时）。ETL需6小时（含缓冲2小时）。ETL含缓冲合计6小时。"
        self.assertEqual(reconcile_text(p,phrase),phrase)

    def test_reduced_scope_retains_route_identity(self):
        from copy import deepcopy
        old=prior()
        new=deepcopy(old)
        new["routes"][0].update(name="compressed project",original_name="SQL")
        rec=describe(old,new)
        self.assertEqual(rec["previous_pick"],rec["current_pick"])
        self.assertEqual(rec["added"],[])

    def test_commitment_vs_trial_and_recall(self):
        from jnit.route_delta import commitment
        p=prior()
        self.assertEqual(commitment("我决定只准备SQL，旧作业能复用吗？",p),0)
        self.assertEqual(commitment("我现在确定这次只准备SQL方向了，时间不变。之前做的哪些还能用？",p),0)
        for text in ("如果只准备SQL呢？","我之前只做SQL，现在合适吗？","我说过只做SQL吗？",
                     "我不确定只准备SQL","现在只准备SQL还是开发？","我还没决定只做SQL","主攻另一个方向"):
            self.assertIsNone(commitment(text,p),text)

    def test_quality_requires_structured_data_context(self):
        from jnit.learning_catalog import relevant_specialty
        self.assertFalse(relevant_specialty("数据质量","Language model pre-training data quality examples"))
        self.assertTrue(relevant_specialty("数据质量","Data validation using dataframe schemas"))

    def test_grading_tool_is_not_the_subject(self):
        from jnit.learning_catalog import courses
        docs=[dict(title="课程",location="course/page/"),
              dict(title="介绍",location="course/page/#1",text="课程实验使用脚本提供全面的自动化测试。")]
        self.assertFalse(list(courses(docs,"自动化测试")))
        docs[1]["text"]="讲解如何用 pytest 编写自动化测试。"
        self.assertTrue(list(courses(docs,"自动化测试")))

    def test_structured_listing(self):
        tag='<script type="application/ld+json">{"@type":"JobPosting","description":"<p>SQL</p>"}</script>'
        self.assertIn("SQL",public_job_text(tag))
        self.assertNotIn("SQL",public_job_text(tag*2))

    def test_code_link_belongs_to_project(self):
        row=dict(topic="RAG",title="group/RAG",url="https://github.com/group/RAG",chapter="",use="")
        file=dict(name="rag.py",type="file",html_url="https://github.com/mismatch/blob/main/rag.py")
        locate(row,[file],{})
        self.assertNotIn("file_url",row)
        file["html_url"]=row["url"]+"/blob/main/rag.py"
        locate(row,[file],{})
        self.assertEqual(row["file_url"],file["html_url"])
