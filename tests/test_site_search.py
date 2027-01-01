"""Offline contracts for the two evidence searches. No API requests."""
import unittest
from unittest.mock import patch

from jnit.agents import invoke
from jnit.coordinator import Coordinator
from jnit.scheduler import run
from jnit.site_search import (PRODUCTS, allowed, canonical, domains, make_plan,
                              site_settings, source_url, validate_report)
from server import create_app


def job(url="https://jobs.example.org/role?postId=21", extra=""):
    return dict(title="智能体应用开发工程师", url=url,
                content="工作职责：设计智能体应用工作流，构建接口。任职要求：熟悉 Python 编程。"
                        + "解决业务问题，落地系统。" * 7 + extra)


class Fake:
    def __init__(self):
        self.calls = []
        self.site_settings = {"职业匹配": ["example.org"]}
        self.requests = []
        self.plan = {"products": ["J02", "J05", "J06"], "queries": [
            dict(item="J02", group="科技招聘", terms=["智能体应用开发工程师"], retry=["智能体开发"])]}

    def ask_research(self, stage, system, payload):
        if stage == "plan":
            self.plan_input = payload
            return self.plan
        self.inputs = payload
        pages = payload["检索结果"]
        findings = []
        if pages:
            findings = [dict(product="J05", statement="要求 Python", quote="熟悉Python 编程",
                             evidence_refs=[pages[0]["id"], "invented"], state="supported")]
        return dict(answer="核对结果", artifact=dict(status="done", findings=findings, sources=[job()]),
                    dispatch_proposals=[])

    def search_sites(self, q):
        self.requests.append(q)
        return [job(), job("https://example.org.outside.cn/"),
                dict(title="只有摘要", url="https://example.org/t", snippet="内容" * 100)]


class SiteContracts(unittest.TestCase):
    def test_config_complete_and_scoped(self):
        self.assertEqual(set(PRODUCTS), {f"{k}{n:02d}" for k, end in [('J', 8), ('I', 11)]
                                         for n in range(1, end+1)})
        self.assertTrue(allowed("https://m.example.org/a", ["example.org"]))
        for u in ("https://example.org.evil.net", "https://example.org@evil.net",
                  "https://example.org:444/a", "https://evil.com/#example.org", "file://example.org",
                  "https://user:token@example.org/", "https://example.org\\@other.example.org"):
            self.assertFalse(allowed(u, ["example.org"]))
        for value in ["https://example.org", "site:example.org", "example.org OR other.cn",
                      "127.0.0.1", "..", [""]]:
            with self.assertRaises(ValueError):
                domains(value)
        self.assertEqual(site_settings({"行业分析": "EXAMPLE.ORG，example.org"}), {"行业分析": ["example.org"]})

    def test_parameters_and_duplicates(self):
        a = "https://example.org/page?postId=1"
        self.assertEqual(canonical(a), canonical(a+"&utm_source=a#2"))
        self.assertNotEqual(canonical(a), canonical(a.replace("=1", "=2")))
        self.assertEqual(source_url(a+"&spm=ad&utm_campaign=abc#1"), a)
        self.assertEqual(source_url("https://terms.alicdn.com/a.html?tk=tracking#1"),
                         "https://terms.alicdn.com/a.html")
        self.assertEqual(source_url(a+"#page=3"), a+"#page=3")

    def test_product_codes_are_not_job_ids(self):
        m = Fake()
        m.plan["queries"][0]["item"] = "J05"
        r = invoke(m, "职业匹配", "J04 和 J05 核对技术与学历", {})
        self.assertNotIn("J04", m.inputs["任务"])
        self.assertIn("硬门槛", m.inputs["用户目标"])
        self.assertNotIn("product", m.inputs["检索结果"][0])
        self.assertEqual(r.artifact["search_trace"]["supported_sources"], 1)

    def test_unsupported_number_is_tentative_even_with_quote(self):
        page = dict(id="S1",url="https://example.org",text="要求硕士学历，拥有研发经验",title="职责")
        value = {"answer":"至少5年","artifact":{"status":"done","findings":[
            {"statement":"J04 要求5年经验","product":"J04","quote":"要求硕士学历",
             "evidence_refs":["S1"],"state":"supported"}]}}
        validate_report(value, ["J04"], [page], {}, {}, None)
        self.assertEqual(value["artifact"]["status"], "partial")
        self.assertNotIn("至少5年",value["answer"])
        self.assertEqual(value["artifact"]["search_trace"]["verified_sources"], 1)
        self.assertEqual(value["artifact"]["search_trace"]["supported_sources"], 0)

    def test_name_with_digits_does_not_change_year_check(self):
        page = dict(id="S1",url="https://example.org",text="2027届获得硕士及以上学位",title="Lemon8推荐岗")
        findings = [dict(statement=f"Lemon8要求{year}届硕士",product="J04 硬门槛与资格",
                         quote=page["text"],evidence_refs=["S1"],state="supported") for year in (2027,2026)]
        value = {"answer":"年份核查","artifact":{"status":"done","findings":findings}}
        validate_report(value, ["J04"], [page], {}, {}, None)
        self.assertEqual([f["state"] for f in value["artifact"]["findings"]],["supported","tentative"])

    def test_product_page_cannot_support_talent_statistics(self):
        page = dict(id="S1",url="https://example.org",text="商家智能体已经上线",title="产品",product="I03")
        findings = [dict(statement="行业岗位更多",product=tag,quote=page["text"],evidence_refs=["S1"],
                         state="supported") for tag in ("I06","I07")]
        value = {"answer":"验证需求","artifact":{"status":"done","findings":findings}}
        validate_report(value, ["I03","I06"], [page], {}, {}, None)
        self.assertTrue(all(f["state"]=="tentative" for f in value["artifact"]["findings"]))
        self.assertEqual(len(value["artifact"]["search_trace"]["unassigned"]),1)
        self.assertIn("人才报告", value["answer"])

    def test_site_filter_and_real_quote(self):
        m = Fake()
        result = run(m, "查岗位", role="职业匹配")
        self.assertEqual(result["status"], "single_completed")
        a = result["turns"][0]["artifact"]
        self.assertIn("岗位职责 任职要求 site:example.org", m.requests[0])
        self.assertEqual(a["search_trace"]["queries"][0]["dropped"], {"offsite": 1, "no_body": 1})
        self.assertEqual(len(a["sources"]), 1)
        self.assertEqual(a["findings"][0]["quote"], "熟悉 Python 编程")
        self.assertEqual(a["findings"][0]["evidence_refs"], ["singleS1"])
        self.assertNotIn("outside.cn", str(m.inputs))

    def test_no_out_of_scope_expansion(self):
        m = Fake()
        pages = [job("https://other.org"), {**job(), "final_url": "https://other.org/x"}]
        with patch.object(m, "search_sites", return_value=pages) as search:
            r = invoke(m, "职业匹配", "看职位", {})
        self.assertEqual(len(search.call_args_list), 2)
        self.assertTrue(all(c.args[0].endswith("site:example.org") for c in search.call_args_list))
        self.assertEqual(r.artifact["status"], "partial")
        self.assertEqual(r.artifact["sources"], [])

    def test_cannot_inject_site_or_personal_data(self):
        for keyword in ["abc site:outside.cn", "OR", "手机号13800000000", "C:\\Users\\me", "sk-abc"]:
            m = Fake()
            m.plan["queries"][0]["terms"] = [keyword]
            with self.assertRaises(ValueError):
                invoke(m, "职业匹配", "核对要求", {})
            self.assertFalse(m.requests)

    def test_local_only(self):
        m = Fake()
        for role, target in [("职业匹配", "仅核J06个人证据"), ("行业分析", "I09")]:
            invoke(m, role, target, {})
        self.assertEqual(m.requests, [])

    def test_planner_priority(self):
        m = Fake()
        m.plan = {"products":["I03","I06","I08"], "queries":[
            dict(item="I03",group="产品公示",terms=["库存",str(i)]) for i in range(4)]}
        m.plan["queries"].append(dict(item="I08",group="政策原文",terms=["限制"]))
        _, plan = make_plan(m, "行业分析", "电商智能体招聘趋势", {}, None)
        self.assertEqual(len(plan), 4)
        self.assertIn("I06", [p["product"] for p in plan])
        self.assertIn("I08", [p["product"] for p in plan])
        self.assertEqual(plan[0]["product"], "I06")

    def test_talent_comparison_needs_talent_evidence(self):
        page = dict(id="S1",url="https://example.org",text="商家智能体已经上线",title="产品")
        value = {"answer":"可以应用","artifact":{"status":"done","findings":[
            {"statement":"有产品","product":"I03","quote":"智能体已经上线",
             "evidence_refs":["S1"],"state":"supported"}]}}
        validate_report(value, ["I03","I06"], [page], {}, {}, None)
        self.assertIn("人才报告",value["answer"])
        self.assertEqual(value["artifact"]["status"], "partial")

    def test_group_source_is_registered(self):
        m = Fake()
        c = Coordinator("岗位门槛")
        task = c.opening("职业匹配")
        reply = invoke(m, "职业匹配", task["question"], {"用户目标": c.goal}, dispatch=task)
        a = c.ingest(task, reply, 1)
        self.assertEqual(a["findings"][0]["evidence_refs"], [task["id"]+"S1"])
        self.assertEqual(a["findings"][0]["state"], "supported")

    def test_invalid_quote_does_not_become_evidence(self):
        value = {"answer":"断言见 https://foo.com","artifact":{"status":"done","findings":[
            {"statement":"错误","quote":"完全无关的引文","evidence_refs":["S1"],"state":"supported"}]}}
        page = dict(id="S1",url="https://example.org",text="原文在这里",title="资料")
        validate_report(value, ["J04"], [page], {}, {}, None)
        self.assertEqual(value["artifact"]["status"], "partial")
        self.assertNotIn("foo.com", value["answer"])
        self.assertEqual(value["artifact"]["findings"][0]["state"], "tentative")

    def test_server_validates_before_calling(self):
        client = create_app(Fake).test_client()
        response = client.post("/api/runs", json={"goal":"问题", "role":"职业匹配",
                        "start_analysis":True, "site_settings":{"职业匹配":"test.org OR other.com"}})
        self.assertEqual(response.status_code, 400)
        self.assertIn("科技招聘", client.get("/api/status").json["site_groups"])
