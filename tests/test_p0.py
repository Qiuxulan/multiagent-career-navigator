"""Offline P0 checks. Fixtures contain no user data."""
from unittest import TestCase
from unittest.mock import Mock

from jnit.council import active_rows
from jnit.model import IncompleteOutput, ServiceUnavailable
from jnit.personal.evidence import EvidenceLedger
from jnit.personal.grounding import material_observations
from jnit.search_constraints import open_status, field_audit
from jnit.segments import profile_parts, report_parts, plan_parts, review_parts
from jnit.site_search import run_research
from tests.test_learning import design
from tests.test_site_search import Fake, job


class MaterialScope(TestCase):
    def setUp(self):
        self.src = dict(id="E", category="course", kind="local_file",
                        text="本节练习 SQL 窗口函数，比较分区内排名。")
        self.item = dict(source="E", scope="exposure", status="inferred",
                         basis="course_assumption", quote="本节练习 SQL 窗口函数",
                         fact="已掌握 SQL 窗口函数")

    def test_retain_inference_and_ground_only_literal_topic(self):
        rows = material_observations([self.item], {"E": self.src})
        claims, rejected = EvidenceLedger().accept(rows+[self.item], {"E": self.src}, "选岗")
        self.assertFalse(rejected)
        self.assertEqual([v["status"] for v in claims], ["supported", "inferred"])
        self.assertNotIn("掌握", claims[0]["fact"])
        self.assertEqual(claims[0]["provenance"], "课程材料")
        f = dict(id="A1F1", statement=claims[0]["fact"], provenance="课程材料", state="supported")
        art = dict(role="个人分析", intent="profile_overview", findings=[f])
        _, _, own = active_rows({"协作状态": dict(artifacts=[art], decision_refs=["A1F1"])})
        self.assertIn("窗口函数", own["个人分析"][0][1])

    def test_no_promotion(self):
        for change in ({"scope":"contribution"}, {"quote":"缺失的 SQL 内容"},
                       {"status":"pending"}, {"basis":"self_report"}):
            self.assertFalse(material_observations([dict(self.item, **change)], {"E":self.src}))
        for change in ({"reference_only":True}, {"kind":"self_report"}, {"category":"profile"}):
            self.assertFalse(material_observations([self.item], {"E":dict(self.src, **change)}))


class BoundedOutput(TestCase):
    def test_review_only_missing_index_and_keep_negatives(self):
        call = Mock(side_effect=[{"verdicts":[{"index":0,"verdict":"supported"},
                                               {"index":2,"verdict":"unsupported"}]},
                                 {"verdicts":[{"index":1,"verdict":"inferred"},
                                               {"index":2,"verdict":"supported"}]}])
        out = review_parts(call, [{"index":n} for n in range(3)], {})
        self.assertEqual(call.call_args.args[0], [{"index":1}])
        self.assertEqual(out[2]["verdict"], "unsupported")
        self.assertEqual(len(out), 3)

    def test_keep_completed_batches_on_truncation(self):
        ask = Mock(side_effect=[{"claims":[dict(source="0"),dict(source="7")]},
                                IncompleteOutput("截断"),{"claims":[dict(source="8")]}])
        trace = {}
        out = profile_parts(ask, "", {"本轮材料":{str(i):{"text":"文"*500} for i in range(9)}}, trace)
        self.assertEqual([c["source"] for c in out["claims"]], ["0","8"])
        self.assertEqual(trace["profile_batches"][0]["failed"], [2])

    def test_web_batch_failure_retains_siblings(self):
        model = Mock()
        model.ask_research.side_effect = [
            dict(answer="first", artifact=dict(status="done",findings=[dict(evidence_refs=["0","8"])])),
            IncompleteOutput("截断"),
            dict(answer="last",artifact=dict(status="done",findings=[dict(evidence_refs=["8"])]))]
        trace = {}
        out = report_parts(model,"",{"检索结果":[dict(id=str(i)) for i in range(9)]},trace)
        self.assertEqual([f["evidence_refs"] for f in out["artifact"]["findings"]], [["0"],["8"]])
        self.assertEqual(out["artifact"]["status"], "partial")
        self.assertEqual(trace["report_batches"]["failed"], [2])

    def test_never_swallow_account_error(self):
        with self.assertRaises(ServiceUnavailable):
            review_parts(Mock(side_effect=ServiceUnavailable("402")), [{"index":0}], {})

    def test_patch_missing_gate_only(self):
        draft = design()
        del draft["routes"][1]["tasks"][1]["gate"]
        gen = Mock(side_effect=[draft,dict(routes=[dict(tasks=[dict(index=1,gate="通过5例",hours=[5]*4)])])])
        plan = plan_parts(gen, "设计", {}, {})
        self.assertEqual(gen.call_args.args[1]["缺失字段"], {"1":["gate"]})
        self.assertEqual(plan["routes"][0],draft["routes"][0])
        self.assertEqual(plan["routes"][1]["tasks"][1]["hours"],[1,2,1,0])
        self.assertEqual(plan["routes"][1]["tasks"][1]["gate"], "通过5例")

    def test_route_generation_does_not_repeat_others(self):
        draft = design()
        tasks = draft["routes"][1].pop("tasks")
        gen = Mock(side_effect=[draft,{"routes":[dict(tasks=tasks)]}])
        plan = plan_parts(gen, "计划", {"本次预算":{"available":24}}, {})
        self.assertEqual(gen.call_args.args[1]["方向"]["name"],"算法")
        self.assertEqual(gen.call_args.args[1]["本次预算"]["available"],24)
        self.assertEqual(plan["routes"][1]["tasks"],tasks)


class SearchGuards(TestCase):
    def test_website_and_redirect_checked_on_every_retry(self):
        m = Fake()
        m.site_settings = {"职业匹配":["liepin.com","jobs.bytedance.com"]}
        m.plan["queries"][0]["group"] = "综合招聘"
        req = []
        def search(q):
            req.append(q)
            return [job("https://www.liepin.com/x"),
                    dict(job("https://jobs.bytedance.com/a"),final_url="https://www.liepin.com/x")]
        m.search_sites = search
        out = run_research(m, "职业匹配", "去官网找还在招的岗位", {}, None, "")
        self.assertEqual(len(req), 2)
        self.assertTrue(all("site:jobs.bytedance.com" in q and "liepin.com" not in q for q in req))
        self.assertFalse(out["artifact"]["sources"])
        self.assertEqual(out["artifact"]["status"],"partial")

    def test_constraints_do_not_expand_custom_domains(self):
        m = Fake()
        out = run_research(m,"职业匹配","核实岗位",{},dict(id="D1",intent="verify_job_evidence",
                           search_constraints=dict(source_type="company_official",required_fields=["投递状态"])), "")
        self.assertFalse(m.requests)
        self.assertEqual(out["artifact"]["status"],"partial")

    def test_untrusted_site_cannot_be_authorized_by_a_task(self):
        m=Fake()
        out=run_research(m,"职业匹配","核实岗位",{},dict(id="D1",intent="verify_job_evidence",
                         allowed_hosts=["outside.org"]), "")
        self.assertFalse(m.requests)
        self.assertFalse(out["artifact"]["sources"])

    def test_date_or_button_is_not_live_status(self):
        self.assertEqual(open_status("2025年发布，立即投递"),"unknown")
        self.assertEqual(open_status("招聘中，报名截止2020年1月2日"),"closed")

    def test_no_cross_page_field_join(self):
        a, b = "正在招聘该实习岗位", "要求熟悉 Python 编程"
        pages = [dict(id="1",text=a),dict(id="2",text=b)]
        trace = dict(constraints=dict(required_fields=["投递状态","Python要求"]))
        rows = [dict(quote=p["text"], evidence_refs=[p["id"]],state="supported") for p in pages]
        self.assertTrue(field_audit(pages,rows,trace))
        pages[0]["text"] += b
        rows.append(dict(quote=b,evidence_refs=["1"],state="supported"))
        self.assertFalse(field_audit(pages,rows,trace))


class ScopingAndRecovery(TestCase):
    def test_syntax_not_a_personal_contribution(self):
        from jnit.personal.grounding import structural_observations
        src = dict(kind="local_file",category="project",path="demo.py",
                   text="def clean_rows(records):\n    pass")
        result=structural_observations({"S1":src}, "数据开发实习")
        self.assertEqual(result[0]["scope"],"project")
        self.assertIn(result[0]["quote"],src["text"])
        self.assertNotIn("本人",result[0]["fact"])
        self.assertFalse(structural_observations({"S1":dict(src,reference_only=True)}, "数据开发实习"))

    def test_constrained_request_reaches_execution(self):
        from jnit.agenda import Agenda
        c=Agenda("查实习岗位",0,"quality")
        proposal=dict(intent="verify_job_evidence",question="核实岗位",reason="投递",
                      basis_refs=["USER_GOAL"])
        plain=c.add(proposal,"用户")
        spec=dict(source_type="company_official",required_fields=["投递状态"])
        narrow=c.add(dict(proposal,search_constraints=spec),"A1")
        self.assertNotEqual(narrow["id"],plain["id"])
        self.assertEqual(narrow["search_constraints"],spec)
        m=Fake()
        out=run_research(m,"职业匹配",narrow["question"],{},narrow,"")
        self.assertFalse(m.requests)
        self.assertFalse(out["artifact"]["sources"])

    def test_only_failed_route_is_retried(self):
        draft=design()
        first=draft["routes"][0].pop("tasks")
        second=draft["routes"][1].pop("tasks")
        ask=Mock(side_effect=[draft,dict(routes=[dict(tasks=first)]),
                              IncompleteOutput("截断"),dict(routes=[dict(tasks=second)])])
        checkpoint={}
        with self.assertRaises(IncompleteOutput):
            plan_parts(ask,"",{}, {},checkpoint)
        result=plan_parts(ask,"",{}, {},checkpoint)
        self.assertFalse(checkpoint)
        self.assertEqual(ask.call_count,4)
        self.assertEqual([z["tasks"] for z in result["routes"]],[first,second])

    def test_keep_unrequested_route_fields(self):
        draft=design()
        del draft["routes"][0]["risk"]
        ask=Mock(side_effect=[draft,{"routes":[dict(risk="合规问题",name="任意改名")]}])
        result=plan_parts(ask,"",{}, {})
        self.assertEqual(result["routes"][0]["risk"],"合规问题")
        self.assertEqual(result["routes"][0]["name"],"后端")

    def test_web_repair_sends_one_page_without_rewriting_valid_fields(self):
        m = Mock()
        one = dict(product="J01", statement="第一条", quote="第一条原文",
                   evidence_refs=["p1"],state="supported")
        two = dict(product="J01", statement="第二条", evidence_refs=["p2"],state="supported")
        m.ask_research.side_effect = [
            dict(artifact=dict(findings=[one,two])),
            dict(artifact=dict(findings=[dict(index=1,quote="第二条原文",product="J02",statement="改写")]))]
        payload = {"检索结果":[dict(id="p1",text="第一条原文"),dict(id="p2",text="第二条原文")],
                   "每条判断的product必选其一":["J01","J02"]}
        out = report_parts(m,"核查",payload,{})
        self.assertEqual([x["id"] for x in m.ask_research.call_args.args[2]["检索结果"]], ["p2"])
        self.assertEqual(out["artifact"]["findings"][1],dict(two,quote="第二条原文",product="J01",statement="第二条"))
