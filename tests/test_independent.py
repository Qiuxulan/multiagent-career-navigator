"""Independent tasks: local evidence, cost controls, role isolation, and safe publication."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from jnit.study_evidence import retrieval_metrics,order_totals
from jnit.solo_schedule import limits_for,schedule,allocate
from jnit.study_reference import manual_lookup
from jnit.learning import course_only,check_work
from jnit.scheduler import run
from jnit.personal import PersonalSession

ROOT=Path(__file__).resolve().parents[1]


class Solo:
    def __init__(self):
        self.calls=[]
        self.stages=[]
        self.site_settings={"学习规划":["example.org"]}

    def ask_bounded(self,stage,prompt,data,smaller):
        self.stages.append(stage)
        if stage=="path.review":
            return dict(reviews=[dict(task="A1",ref="M1",quote="本人编写订单去重查询",verdict="材料通过")])
        if stage!="path.design":raise AssertionError(stage)
        self.evidence=data["个人佐证"]
        n=data["本次预算"]["weeks"]
        return dict(summary="复算",skills=[dict(name="SQL",state="先测",why="项目",diagnose="查询",fail="回看",refs=["K1"])],
            routes=[dict(name="分析",goal="演示",risk="缺少字段",project="数据复算",
              tasks=[dict(name="核对"+str(i),hours=[1,2,3,1],gate="2 笔 57 元",output="报告",fail="逐条查",refs=["K1","S1"]) for i in range(n)])],
            switch="时间不足时删除扩展项",deferred=["不做看板"])


class IndependentTests(TestCase):
    def test_search_sample_is_not_executed(self):
        path=ROOT/"examples/search/eval_demo.py"
        value=retrieval_metrics('raise Exception()\n'+path.read_text("utf8"))
        self.assertEqual(value["values"],{"hits":{"1":2,"2":3},"total":3})
        with self.assertRaises(ValueError):retrieval_metrics("cases = eval('unsafe')")

    def test_group_baseline(self):
        from jnit.study_evidence import group_probe
        self.assertEqual(group_probe()["values"],[["A",2,1,100],["B",1,1,50]])

    def test_amount_anomaly(self):
        from jnit.study_evidence import order_probes
        self.assertEqual(order_probes()["values"],dict(raw=[2,1,20],filtered=[1,1,20]))

    def test_order_recompute(self):
        csv=(ROOT/"examples/retail/orders.csv").read_text("utf8")
        self.assertEqual(order_totals(csv)["values"],dict(rows=4,orders=3,paid=2,amount="57"))
        header,*data=csv.splitlines()
        self.assertEqual(order_totals("\n".join([header]+data[::-1]))["values"]["amount"],"57")
        with self.assertRaises(ValueError):
            order_totals(header+"\nx,A,2,paid,2026-01-01\nx,A,2,cancelled,2026-01-01")

    def test_explicit_reserve_and_follow_up(self):
        a=limits_for("四周，每周六小时，每周预留一小时机动")
        b=limits_for("只剩两周，每周4小时",a)
        self.assertEqual((a["available"],b["available"],b["reserve_minutes"]),(24,8,60))
        self.assertEqual(limits_for("每周预留30分钟",b)["weekly"],4)
        self.assertEqual(limits_for("改为预留25%",b)["reserve_minutes"],60)
        self.assertNotIn("weekly",limits_for("帮我排个学习计划")["confirmed"])

    def test_exact_integer_schedule(self):
        b=limits_for("4周，每周6小时，每周预留1小时")
        tasks=[dict(id=str(i),minutes=[60,71,89,30]) for i in range(4)]
        p=dict(budget=b,shared=[],routes=[dict(tasks=tasks)],pick=0)
        allocate(p)
        c=schedule(tasks,b)
        self.assertEqual([w["work"] for w in c["schedule"]],[300]*4)
        self.assertEqual(sum(c["components"])+c["buffer_minutes"],24*60)
        b=limits_for("2周，每周1小时，每周预留1小时")
        self.assertGreater(schedule(tasks,b)["shortfall"],0)

    def test_plan_takes_precedence(self):
        self.assertFalse(course_only("安排到每周，也找点学习资源"))
        self.assertTrue(course_only("帮我找课程"))

    def test_independent_learning_invokes_no_profile(self):
        m=Solo()
        with patch.object(PersonalSession,"analyze",side_effect=AssertionError("另一个角色")):
            run1=run(m,"我会 SQL，4周每周6小时，每周预留1小时机动。不联网。",role="学习规划",materials=str(ROOT/"examples/retail"))
            run2=run(m,"改成两周，每周四小时，不联网。",role="学习规划",context=run1["turns"],materials=str(ROOT/"examples/retail"))
        self.assertEqual(m.stages,["path.design","path.design"])
        for job,total in ((run1,24),(run2,8)):
            self.assertEqual([r["role"] for r in job["turns"]],["学习规划"])
            self.assertNotIn("delivery_error",job["turns"][0])
            d=job["report"]["sections"][0]["independent"]
            self.assertTrue(d["complete"])
            self.assertEqual(d["budget"]["available"],total)
            self.assertIn("57",d["evidence"]["calculations"][0]["result"])
            self.assertEqual(d["tasks"][1]["needs"],["A1"])
        self.assertTrue(d["changes"])
        self.assertIn("K1",[c["id"] for c in m.evidence])

    def test_receipt_is_not_a_completed_test(self):
        task=dict(id="A1",minutes=[10,20,30,0],gate="运行通过")
        p=dict(budget=limits_for("两周每周4小时"),pick=0,version=1,shared=[],routes=[dict(tasks=[task])])
        data={"独立复验":True,"个人佐证":[dict(id="M1",state="supported",provenance="材料事实",quote="本人编写订单去重查询")]}
        check_work(Solo(),p,data,data)
        self.assertEqual(p["reviews"][0]["verdict"],"待验证")

    @patch("jnit.study_reference.requests.get")
    def test_manuals_obey_custom_site_filter(self,get):
        p=dict(pick=0,shared=[],routes=[dict(project="SQL去重与汇总",tasks=[])])
        self.assertFalse(manual_lookup(Solo(),p)[0])
        get.assert_not_called()

    @patch("jnit.study_reference.requests.get")
    def test_official_page_needs_real_quote(self,get):
        response=get.return_value.__enter__.return_value
        response.status_code=200
        response.iter_content.return_value=[b"<p>Nothing relevant</p>"]
        p=dict(pick=0,shared=[],routes=[dict(project="SQL去重",tasks=[])])
        self.assertFalse(manual_lookup(None,p)[0])
        response.iter_content.return_value=[b"<p>row_number() The number of the row in the test partition.</p>"]
        r,s,trace=manual_lookup(None,p)
        self.assertEqual(trace["verified_sources"],1)
        self.assertEqual(r[0]["quote"],s[0]["text"])
