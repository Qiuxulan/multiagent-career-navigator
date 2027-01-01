"""Contract and counterexample tests for the two single-role market reports."""
import unittest
from unittest.mock import patch
from jnit.job_audit import candidate,attendance,decide,extract_skills,deadline,matrix,extract
from jnit.industry_audit import verify,sample_rates,conclusions
from jnit.market_sources import source,split_input,quality_jd,acquire,build_queries,outdated,verify_public
from jnit.scheduler import run

SURVEY=source("I3","2024、2025 年连续追踪相同的 100 家样本门店，使用自动周报的分别为 30 家和 45 家。")
JOBS="""按 2026-06-01 核对，我大三本科每周可到岗3天，会 SQL，未提供 Python 项目。
J1 甲公司，数据分析实习，岗位 DA01。按订单表统计经营指标。本科在读，每周至少 3 天，必须会 SQL，有 Python 项目优先。截止 2026-06-30。
J1 副本 甲公司 DA01，同一地点同一批次，转载 J1。
J2 乙公司，数据开发实习，岗位 DE02。开发数据管道。本科在读，每周至少 4 天，必须掌握 SQL 和 Python，Spark 优先。截止 2026-06-30。
J3 丙公司，数据分析实习，岗位 DA03。完成经营报表。硕士在读，必须会 SQL，截止日未注明。"""


class Mock:
    def __init__(self):
        self.calls=[]
        self.site_settings={}
    def ask_bounded(self,stage,prompt,data,small):
        if stage=="market.jobs":return {"items":[]}
        raise AssertionError(stage)
    def search_sites(self,query):
        return [{"title":"聚合页","url":"https://elsewhere.com/job","content":"详情"*200}]


class MarketTests(unittest.TestCase):
    def test_computed_ratio_and_change(self):
        a=sample_rates([SURVEY],"")
        self.assertEqual((a['points'],a['relative']),('15','50'))
        b=sample_rates([SURVEY],"2025年另选200家不同地区门店，其中90家使用自动周报")
        self.assertEqual(b['rates'],["30","45"])
        self.assertFalse(b["comparable"])
        self.assertNotIn("relative",b)
        self.assertNotIn("points",b)
        judgments=conclusions({"assessments":[dict(topic="采用率上升",grade="直接支持",reason="持续增长",refs=["I3"])]},[dict(id="I3")],b)
        self.assertNotIn("持续增长",judgments[0]["reason"])
        self.assertIn("90/200",judgments[0]["reason"])

    def test_zero_and_invalid(self):
        p=source("I1",SURVEY['text'].replace("30 家","0 家"))
        self.assertIsNone(sample_rates([p],"")['relative'])
        self.assertIsNone(sample_rates([p],"2025年另选20家门店，其中90家使用"))

    def test_reprinted_source_not_counted_as_independent(self):
        pages=[source("I1","产品发布。可以自动生成经营周报。"),source("I2","媒体转载 I1 发布稿说将会替代分析师。")]
        result=verify(pages,{},dict(excluded=[]))
        self.assertEqual(result[1]["original"],"I1")
        report={"assessments":[dict(topic="分析岗位数量减少",grade="直接支持",reason="产品自动化",refs=["I1"])]}
        self.assertEqual(conclusions(report,result,None)[0]["grade"],"缺少依据")

    def test_wrong_quote_and_fabricated_source_are_dropped(self):
        pages=[source("I1","报告说采用率为百分之三十。",url="https://example.org")]
        self.assertFalse(verify(pages,{"I1":{"quote":"报告说采用率为百分之五十。"}},dict(excluded=[])))
        self.assertFalse(conclusions({"assessments":[dict(topic="趋势",grade="直接支持",reason="I9",refs=["I9"])]},[],None))

    def test_explicit_scope_and_redirects(self):
        m=Mock()
        pages,trace=acquire(m,"J",{},"帮我看数据分析实习",["example.org"],["数据分析"])
        self.assertFalse(pages)
        self.assertTrue(trace["queries"])
        self.assertTrue(all(q["hosts"]==["example.org"] for q in trace['queries']))
        self.assertEqual(quality_jd("职位搜索","职责要求","https://example.org","数据分析"),"聚合或经验页")

    def test_grade_not_overruled_by_summary(self):
        p=source("J1","甲公司，本科 3天／周。负责统计订单。在读大四 or研究生，必须掌握 SQL。截止日期：2027-01-18",goal="开发")
        job=decide(extract(p,{}),candidate("大三本科每周3天，会SQL"),p["text"],"2026-12-31")
        self.assertTrue(any("年级不符" in x for x in job["conflicts"]))
        self.assertEqual(job["status"],"仅参考")

    def test_unverified_or_closed_never_prioritized(self):
        p=source("J1","甲公司，数据分析实习。本科在读，每周至少 3 天，必须会 SQL。按订单表统计经营指标。截止 2027-06-30。",goal="分析")
        person=candidate("大三本科，每周到岗3天，会 SQL")
        job=extract(p,{})
        job.update(origin_pending=True)
        decide(job,person,p["text"],"2026-12-31")
        self.assertEqual(job["status"],"需核对")
        job.update(closure={"quote":"该职位已下线"})
        decide(job,person,p["text"],"2026-12-31")
        self.assertEqual(job["status"],"仅参考")
        self.assertEqual(job["validity"],"已下线")

    def test_negative_receipt_is_bound_to_the_check_date(self):
        from jnit.market import closure_receipts
        import json
        from datetime import date
        from unittest.mock import Mock as Stub
        p=Stub()
        p.read_text.return_value=json.dumps([dict(checked=date.today().isoformat(),quote="该职位已下线",url="x"),
          dict(checked="2020-01-01",quote="该职位已下线",url="y"),dict(checked=date.today().isoformat(),quote="在招",url="z")])
        self.assertEqual(list(closure_receipts(p)),["x"])

    def test_live_status_requires_deadline(self):
        self.assertEqual(deadline("2026-01-01 刷新，99+职位在招","2026-01-02")[0],"日期未知")
        self.assertEqual(deadline("截止日期：2026-01-01","2026-01-02")[0],"已过期")
        self.assertEqual(deadline("投递时间：2026年1月2日-2026年3月1日","2026-01-02")[0],"在标示期内")
        self.assertEqual(deadline("岗位已结束，截止 2028-01-01","2026-06-30")[0],"已结束")

    def test_or_and_preferred(self):
        a=extract_skills("必须熟悉 SQL 或 Python，Spark 优先。",[])
        self.assertEqual([a[k]["type"] for k in ("SQL","Python","Spark")],["可选","可选","优先"])
        b=extract_skills("必须熟悉 Java/Scala 编程语言。",[])
        self.assertEqual(b["Scala"]["type"],"可选")

    def test_shift_and_tie(self):
        self.assertEqual(attendance("每周 4 天，连续实习 3 个月")[0],4)
        self.assertEqual(attendance("3天／周")[0],3)
        self.assertEqual(candidate("每周三天，改为每周四天")["days"],4)
        self.assertNotIn('Python',candidate("会SQL，Python还不熟")["known"])

    def test_job_acceptance(self):
        a=run(Mock(),JOBS,role="职业匹配")
        doc=a["report"]["sections"][0]["independent"]
        self.assertEqual([t["role"] for t in a["turns"]],["职业匹配"])
        self.assertEqual([j["id"] for j in doc["jobs"]],["J1","J2","J3"])
        self.assertEqual(doc["jobs"][0]["status"],"可优先投")
        self.assertTrue(doc["jobs"][1]["conflicts"])
        self.assertEqual(doc["jobs"][2]["validity"],"日期未知")
        m={x["name"]:x["counts"] for x in doc["matrix"]}
        self.assertEqual(m["SQL"],{"必需":3})
        self.assertEqual(m["Python"],{"必需":1,"优先":1,"未提及":1})
        b=run(Mock(),JOBS+"\n本轮变更：现在每周能到岗4天",role="职业匹配",context=a["turns"])
        d=b["report"]["sections"][0]["independent"]
        self.assertFalse(d['jobs'][1]['conflicts'])
        self.assertEqual(d["jobs"][1]["missing"],["Python"])
        self.assertIn("乙公司",d["changes"][-1])

    def test_empty_result_is_partial(self):
        m=Mock()
        result=run(m,"数据分析实习，只用给定原文，不联网",role="职业匹配")
        self.assertFalse(result["report"]["sections"][0]["independent"]["complete"])

    def test_date_boundary(self):
        self.assertTrue(outdated("2016年中国连锁百强","https://ccfa.org.cn","", "", "看当前数据"))
        self.assertFalse(outdated("2016年中国连锁百强","https://ccfa.org.cn","", "", "看2016年数据"))

    @patch("jnit.market_sources._requests",return_value=[])
    def test_direct_url_must_respect_limit(self,fetch):
        acquire(Mock(),"J",{},"读取 https://fake.org/job/12345",["example.org"],[])
        self.assertEqual(fetch.call_args[0][1],[])

    @patch("requests.get")
    def test_public_recheck_needs_exact_quote(self,fetch):
        r=fetch.return_value.__enter__.return_value
        r.status_code=200
        r.encoding="utf8"
        r.iter_content.return_value=[b"<h1>no proof</h1>"]
        p=source("J1","a real credential",url="https://www.nowcoder.com/jobs/detail/91",verify_quotes=["a real credential"])
        trace={}
        verify_public([p],trace)
        self.assertEqual(trace['origin_verified'],0)
