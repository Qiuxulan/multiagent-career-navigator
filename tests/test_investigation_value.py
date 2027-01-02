"""Regression cases for optional investigation, comparison and evidence scope."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from jnit.cooperation import Collaboration, J, P, I
from jnit.decision_gate import decisions
from jnit.delivery_b import audit_response
from jnit.negotiation import comparison, assess_change
from jnit.routing import resolve
from jnit.route_delta import commitment
from jnit.learning_catalog import courses, locate
from jnit.market_sources import original_link, verify_public
from jnit.action_report import positions


def plan():
    return dict(id="A3",role="学习规划",findings=[dict(id="A3F1",product="L03")],
                learning=dict(pick=1,routes=[dict(name="乙"),dict(name="试做",original_name="甲")]))


class Investigation(TestCase):
    def setUp(self):
        self.c=c=Collaboration("确定投递顺序")
        c.artifacts=[dict(id="A1",intent="profile_overview",role=P,event="U",
                          findings=[dict(id="P",statement="有设计经验，独立实现需实测")]),
                     dict(id="A2",intent="compare_roles",role=J,findings=[dict(id="J",statement="优先工程")])]
        self.t=dict(id="T",origin="A2",role=P,intent="verify_skill",status="pending",basis_refs=["J"],
                    question="能独立实现吗",reason="影响排序",
                    return_requests=[dict(artifact="A2",role=J,question="能独立实现吗",impact="影响排序")])
        c.tasks["T"]=self.t
        self.row=dict(id="T",decision="investigate",prior=["P"],incoming=["J"],reason="仅项目事实",
                      reopen="新增实测记录",value=dict(access="external",source="现场演示",
                      effect="决定要不要补练",alternative="安排独立重写"))

    def run_gate(self):
        model=SimpleNamespace(delivery_enabled=True,ask_bounded=lambda *args:dict(items=[self.row]))
        with patch("jnit.decision_gate.live",return_value=True):
            return decisions(self.c,model,[self.t])

    def test_future_observation_returns_boundary_with_reopen(self):
        self.c.refs.update(["A1","A2","P","J"])
        self.assertTrue(self.run_gate())
        self.assertEqual(self.t["deferred"]["reopen"],"新增实测记录")
        self.assertEqual(self.c.decision_log[-1]["decision"]["decision"],"defer")
        self.assertTrue(any("安排独立重写" in x["question"] for x in self.c.tasks.values()))

    def test_new_evidence_keeps_exact_same_probe(self):
        self.row["value"].update(access="now",source="未读提交记录")
        self.assertFalse(self.run_gate())
        self.assertEqual(self.t["inquiry"]["source"],"未读提交记录")
        self.assertEqual(self.t["status"],"pending")

    def test_user_request_cannot_be_deferred(self):
        self.t.update(event="U1")
        self.assertFalse(self.run_gate())

    def test_no_silent_drop_on_malformed_assessment(self):
        self.row["value"].pop("effect")
        self.assertFalse(self.run_gate())
        self.assertNotIn("deferred",self.t)

    def test_defer_requires_live_evidence_on_both_sides(self):
        self.row.update(incoming=["obsolete"])
        self.assertFalse(self.run_gate())

    def test_missing_goal_product_keeps_work(self):
        self.t.update(origin="问题缺口")
        self.assertFalse(self.run_gate())

    def test_context_change_reopens_review(self):
        self.row["value"].update(access="now")
        self.run_gate()
        self.run_gate()
        self.assertEqual(len(self.c.decision_log),1)
        self.c.context.update(预算=12)
        self.run_gate()
        self.assertEqual(len(self.c.decision_log),2)


class Feedback(TestCase):
    def audit(self,**decision):
        c=SimpleNamespace(tasks={},view=lambda:dict(decision_refs=["A3F1"],artifacts=[plan()]))
        t=dict(id="F",event="U",role=I,op="respond",question="比较备选")
        a=dict(id="A4",findings=[])
        model=SimpleNamespace(delivery_enabled=True,ask_bounded=lambda *args:dict(answered=False,gap="缺对比",**decision))
        with patch("jnit.deliverables.publish"):
            audit_response(c,model,dict(dispatch=t,artifact=a,chat_text="说明"))
        return next(iter(c.tasks.values()))

    def test_missing_comparison_does_not_force_a_web_search(self):
        self.assertEqual(self.audit()["op"],"respond")
        self.assertEqual(self.audit(repair="lookup")["op"],"respond")

    def test_research_possible_for_real_gap_with_baseline(self):
        task=self.audit(repair="lookup",source="行业报告",effect="改变预期")
        self.assertEqual(task["op"],"verify_premise")
        self.assertIn("主线：甲",task["question"])

    def test_brief_request_does_not_expand_unasked_secondary(self):
        ev=dict(kind="question",owner=J,text="简单比较技术支持，能作为备选吗")
        dto=dict(kind="explore",owner=J,scope="explain",also=["horizon"],focus="技术支持",secondary_owner=I)
        r=resolve(SimpleNamespace(intent_router=True,ask_bounded=lambda *args:dto),ev,"工作方向",[])
        self.assertEqual((r["kind"],r["secondary"],r["intents"]),("question","",["question"]))

    def test_real_second_question_retained(self):
        text="技术支持适合我吗？未来会萎缩吗？"
        dto=dict(kind="question",owner=J,secondary_owner=I,secondary_question="未来会萎缩吗？")
        r=resolve(SimpleNamespace(intent_router=True,ask_bounded=lambda *args:dto),
                  dict(kind="question",owner=J,text=text),"",[])
        self.assertEqual(r["secondary"],I)

    def test_anchor_is_order_independent_and_skips_hypotheses(self):
        a,b=plan(),plan()
        b["learning"]["routes"].reverse()
        b["learning"]["pick"]=0
        good={"A3F1"}
        self.assertEqual(comparison([a],good),comparison([b],good))
        self.assertEqual(comparison([a,dict(b,branch=True)],good)["主线"],"甲")
        self.assertFalse(comparison([a],set()))

    def test_no_claim_of_real_change_from_a_citation_alone(self):
        def assess(**fields):
            return assess_change(dict(impact=dict(kind="revise",prior="old",incoming="new",why="门槛",**fields)),
                [dict(evidence_refs=["new"])],[dict(id="old")],[dict(id="new")])
        self.assertFalse(assess(before="甲",after="甲"))
        self.assertEqual(assess(before="甲",after="乙")["kind"],"revise")

    def test_selection_is_current_and_unique(self):
        p=dict(routes=[dict(name="平台开发"),dict(name="缩减版",original_name="数据治理")])
        self.assertEqual(commitment("我决定改选数据治理，之前的工作还能用吗？",p),1)
        for msg in ("假如我决定改选数据治理","他决定只做平台开发","我没决定只做平台开发","我只做平台开发，我改选数据治理"):
            self.assertIsNone(commitment(msg,p),msg)


class Sources(TestCase):
    def test_redirect_only_same_public_origin(self):
        url="https://www.liepin.com/job/1"
        self.assertEqual(original_link(url,"/job/2"),"https://www.liepin.com/job/2")
        for loc in ("http://www.liepin.com/job/2","//another.example/job/1","/search","//x@www.liepin.com/job/1"):
            self.assertIsNone(original_link(url,loc))

    def test_only_exact_matches_are_verified(self):
        from unittest.mock import MagicMock
        first,second=MagicMock(),MagicMock()
        for response in (first,second):response.__enter__.return_value=response
        first.status_code=302
        first.headers={"Location":"/job/2"}
        second.status_code=200
        second.encoding="utf8"
        second.iter_content.return_value=["职位要求掌握SQL 仅限2028届 立即申请".encode()]
        p=dict(id="S",url="https://www.liepin.com/job/1",verify_quotes=["职位要求掌握SQL","要求独立开发项目"])
        trace={}
        with patch("requests.get",side_effect=[first,second]):
            verify_public([p],trace)
        item=trace["origin_checks"][0]
        self.assertFalse(item["verified"])
        self.assertEqual(item["quote_matches"],[True,False])

    def test_cohort_and_entry_separate(self):
        src=dict(id="S",url="https://www.liepin.com/job/1",product="J01",verification="已核",
                 origin_verified=True,entry_visible=True,title="开发实习生",
                 requirements=dict(cohort=dict(years=[2028,2028],label="2028届")))
        claim=dict(id="C",quote="限2028届",evidence_refs=["S"])
        turns=[dict(role=J,artifact=dict(sources=[src],findings=[claim]))]
        self.assertEqual(positions(turns,{J:[claim]},"我是2027届")[0]["status"],"仅参考")
        self.assertEqual(positions(turns,{J:[claim]},"查一下2027届岗位")[0]["status"],"原页已核，资格待核")

    def test_topic_section_beats_overview(self):
        rows=[dict(title="SQL入门",location="db/course/"),
              dict(title="课程简介",location="db/course/#intro",text="SQL基础"),
              dict(title="SQL窗口函数",location="db/course/#lab",text="比较不同排序方法")]
        self.assertTrue(max(courses(rows,"SQL"))[1]["url"].endswith("#lab"))

    def test_implementation_name_over_boilerplate(self):
        base="https://github.com/group/rag"
        row=dict(topic="RAG",title="group/rag",url=base,chapter="",use="")
        files=[dict(type="file",name=n,html_url=base+"/blob/main/"+n) for n in ("setup.py","rag.py","rrf.py")]
        locate(row,files,{},dict(name="RRF 融合"))
        self.assertEqual(row["entries"],["rrf.py"])


class Autonomy(TestCase):
    def test_structured_probe_outside_fixed_skills(self):
        from jnit.discourse import peer_probe
        c=SimpleNamespace(tasks={},artifacts=[])
        task=dict(role=I,kind="discussion",question="考虑物流",topic_key="Q")
        peer_probe(c,task,"仓储业数据",dict(access="external",source="内部资料",effect="选型"))
        self.assertEqual(c.tasks,{})
        peer_probe(c,task,"仓储业数据",dict(access="now",source="年报仓储周转率",effect="验证增长"))
        self.assertEqual(len(c.tasks),1)
        self.assertEqual(next(iter(c.tasks.values()))["reason"],"验证增长")

    def test_expand_only_the_needed_domain(self):
        from jnit.discourse import extra_plan
        ev=dict(kind="explore",owner=J,text="把物流也纳入比较")
        dto=dict(kind="explore",owner=J,scope="research",focus="物流",
                 probes=[dict(owner=I,source="年报",effect="测算需求")])
        ev["routing"]=resolve(SimpleNamespace(intent_router=True,ask_bounded=lambda *args:dto),ev,"",[])
        self.assertEqual([p for p in extra_plan(ev) if p[1]!="exchange"],[(I,"compare_industries")])

    def test_merged_question_reassesses_both_sources(self):
        from jnit.agenda_memory import reuse_decision
        art=dict(role=P,task_id="d",findings=[dict(id="x",statement="只确认小组参与")])
        c=SimpleNamespace(artifacts=[art],tasks={},graph={})
        result=dict(decision="boundary",reason="需现场操作",alternative="在项目中重写",
                    reopen="有实测记录时",refs=["x"])
        model=SimpleNamespace(delivery_enabled=True,ask_bounded=lambda *args:result)
        task=dict(role=P,intent="verify_skill",origin="A3",question="合并核验",reason="排序",basis_refs=[],
                  merged_probes=["e"],inquiry=dict(access="now"),inquiry_scope="原问题")
        with patch("jnit.capabilities.live",return_value=True):
            reuse_decision(c,model,task)
        self.assertEqual(task["deferred"]["reopen"],"有实测记录时")
        self.assertTrue(task["reuse_evidence"])

    def test_approved_probe_does_not_pay_for_another_review(self):
        from jnit.agenda_memory import reuse_decision
        task=dict(intent="verify_skill",question="现有文件",inquiry_scope="现有文件",
                  inquiry=dict(access="now",source="验收表",effect="改变预期"))
        reuse_decision(None,SimpleNamespace(delivery_enabled=True),task)
        self.assertEqual(task["coverage_check"]["assessment"],"dispatch.delta")

    def test_reordering_requires_a_substantive_basis_but_allows_change(self):
        from jnit.route_delta import review_choice
        p=plan()["learning"]
        p.update(changes=[])
        change=dict(pick=0,changes=[dict(id="unrelated")])
        self.assertEqual(review_choice(p,change,dict(cooperative=True)),1)
        self.assertFalse(change)
        revised=dict(pick=0,change_basis="新的硬性学历限制")
        self.assertEqual(review_choice(p,revised,dict(cooperative=True)),0)
        self.assertEqual(p["selection_change"]["previous"],"甲")
        self.assertEqual(review_choice(p,{},dict(cooperative=True,align_pick=0)),0)
