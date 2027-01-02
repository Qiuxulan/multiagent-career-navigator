from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from jnit.cooperation import Collaboration,P,J,I,L,owner_for


class ProblemLoopTests(TestCase):
    def source(self):
        c=Collaboration("比较不同方向的长期投入")
        c.refs.add("A1")
        c.artifacts.append(dict(id="A1",role=J,intent="compare_roles",status="done",findings=[]))
        return c

    def request(self,c,intent,question):
        return c.add(dict(intent=intent,question=question,reason="可能改变方向排序",
                          basis_refs=["A1"],trigger="new_finding"),"A1")

    def test_learning_request_is_executable_before_other_roles(self):
        c=self.source()
        t=self.request(c,"compare_paths","两方向的先修与投入有何差异？")
        self.assertEqual(t["role"],L)
        self.assertIn(t,c.eligible())
        self.assertEqual(t["return_requests"][0]["role"],J)

    def test_different_questions_to_same_role_are_not_collapsed(self):
        c=self.source()
        a=self.request(c,"verify_premise","任务自动化会影响哪类职责？")
        b=self.request(c,"verify_premise","企业采用成本有哪些限制？")
        self.assertNotEqual(a["id"],b["id"])
        self.assertEqual(len(c.tasks),2)

    def test_partial_lookup_returns_to_requester_once(self):
        c=self.source()
        t=self.request(c,"verify_premise","哪些变化会影响候选排序？")
        t["status"]="partial"
        c.refs.add("A2")
        result=dict(id="A2",status="partial")
        c.return_results(t,result)
        c.return_results(t,result)
        returned=[v for v in c.tasks.values() if v.get("feedback_return")]
        self.assertEqual(len(returned),1)
        self.assertEqual(returned[0]["role"],J)
        self.assertEqual(returned[0]["intent"],"revise_candidates")
        self.assertEqual(returned[0]["basis_refs"],["A1","A2"])

    def test_profile_overview_delegation_does_not_bounce_back_to_revise_profile(self):
        c=Collaboration("比较后端与数据工程职责")
        c.refs.update({"A1","A2"})
        c.artifacts.append(dict(id="A1",role=P,intent="profile_overview",status="done",
                                findings=[dict(id="A1F1",statement="项目包含SQL去重与销售看板",state="supported")],
                                sources=[dict(id="S1",title="retail/README.md")]))
        t=c.add(dict(intent="compare_roles",question="比较两方向职责",reason="决定方向",
                     basis_refs=["A1"],trigger="new_finding"),"A1")
        t["status"]="done"
        c.return_results(t,dict(id="A2",status="done"))
        self.assertFalse(any(v.get("feedback_return") for v in c.tasks.values()))

    def test_owner_for_routes_material_free_and_comprehensive_questions(self):
        self.assertEqual(owner_for("学习路径比较：后端与数据工程的先修与长期投入怎么安排",P,has_materials=False),L)
        self.assertEqual(owner_for("没有个人材料，帮我比较后端和算法实习岗位门槛",P,has_materials=False),J)
        self.assertEqual(owner_for("请结合我上传的项目和简历，比较后端和数据分析实习",P,has_materials=True),P)
        retail_goal="我在准备数据分析和数据工程实习。请结合这份校园零售项目，比较我更适合先投哪边，核查真实岗位要求和企业业务案例，帮我制定4周、每周6小时的学习与实践方案及验收标准。"
        self.assertEqual(owner_for(retail_goal,P,has_materials=True),P)
        self.assertEqual(owner_for("岗位职责对比：后端与数据工程差别大吗？这次不需要个人画像",P,has_materials=True),J)
        self.assertEqual(owner_for("行业前景分析：AI编程影响哪些任务？这次只回答行业问题",P,has_materials=True),I)


    def test_no_forced_roles_or_learning_plan(self):
        c=self.source()
        c.fill()
        self.assertFalse(c.tasks)
        self.assertEqual(c.ready(),[])
        self.assertFalse(any(t.get("op")=="exchange" for t in c.tasks.values()))

    def test_goal_review_can_finish_without_learning_plan(self):
        c=self.source()
        c.artifacts[0]["findings"]=[dict(id="A1F1",statement="已比较职责与方向")]
        with patch("jnit.problem_loop.live",return_value=True), patch("jnit.problem_loop.workflow_ask",return_value=dict(ready=True,reason="已回答职责问题",checks=[dict(id="Q1",question="职责问题",status="answered",basis_refs=["A1"])],tasks=[])):
            c.review_goal(None)
        self.assertTrue(c.goal_review["ready"])
        self.assertEqual([t["intent"] for t in c.tasks.values()],["finalize_recommendation"])
        self.assertFalse(any(t["role"]==L for t in c.tasks.values()))



    def test_audit_draft_emits_revise_path_when_revision_needed(self):
        from jnit.problem_loop import audit_draft
        from jnit.council import visible_voice
        h={
            "用户目标":"比较数据分析与数据工程并制定4周学习计划",
            "协作状态":{
                "decision_refs":["A2F1","A4F1"],
                "artifacts":[
                    dict(id="A2",role=J,intent="compare_roles",
                         findings=[dict(id="A2F1",statement="岗位要求熟练SQL窗口函数",state="supported")]),
                    dict(id="A4",role=L,intent="draft_path",
                         findings=[dict(id="A4F1",statement="4周计划只做基础查询",state="assumed")],
                         learning=dict(budget=dict(weeks=4,weekly=6,available=24),pick=0,summary="基础查询路线",
                                       routes=[dict(name="数据分析",cost=dict(hours=18,shortfall=0),project="基础查询",
                                                    tasks=[dict(name="基础SELECT",gate="跑通")])])),
                ],
            },
        }
        dispatch=dict(role=J,intent="audit_fit",question="审查方案是否覆盖岗位门槛",basis_refs=["A4","A2"])
        dto=dict(answer="当前方案未覆盖JD里的窗口函数硬门槛，建议补充窗口函数验收任务。",
                 needs_revision=True,
                 findings=[dict(statement="方案缺少窗口函数实操验证，与岗位原文存在缺口",evidence_refs=["A2F1","A4F1"])],
                 changes=["在第2周增加窗口函数对账任务与验收标准"],unresolved=[])
        with patch("jnit.problem_loop.workflow_ask",return_value=dto):
            reply=audit_draft(None,h,dispatch)
        self.assertTrue(reply.artifact["audited"])
        self.assertTrue(reply.artifact["needs_revision"])
        self.assertEqual(reply.dispatch_proposals[0]["intent"],"revise_path")
        self.assertIn("窗口函数",visible_voice(self.source(),dict(reply.artifact,role=J,intent="audit_fit")))

    def test_reconcile_return_uses_existing_refs_without_web_search(self):
        from jnit.problem_loop import reconcile_return
        h={
            "用户目标":"比较后端与数据工程职责及长期投入",
            "协作状态":{
                "decision_refs":["A1F1","A2F1"],
                "artifacts":[
                    dict(id="A1",role=J,intent="compare_roles",
                         findings=[dict(id="A1F1",statement="后端重高并发与稳定性",state="supported")]),
                    dict(id="A2",role=L,intent="compare_paths",
                         findings=[dict(id="A2F1",statement="后端偏深度，数据工程偏广度",state="assumed")]),
                ],
            },
        }
        dispatch=dict(role=J,question="核对学习规划返回",basis_refs=["A1","A2"],feedback_return=True)
        dto=dict(answer="结合长期投入差异，后端需持续深化稳定性与存储。",
                 findings=[dict(statement="后端兼顾高并发职责与深度演进",evidence_refs=["A1F1","A2F1"])],
                 changes=["补入长期学习深度维度"],unresolved=[],dispatch_proposals=[])
        with patch("jnit.problem_loop.workflow_ask",return_value=dto):
            reply=reconcile_return(None,h,dispatch)
        self.assertTrue(reply.artifact.get("reconciled"))
        self.assertEqual(reply.artifact["findings"][0]["evidence_refs"],["A1F1","A2F1"])

    def test_learning_compare_keeps_allowed_actions_and_summary_voice(self):
        from jnit.learning import inputs
        from jnit.council import visible_voice
        c=self.source()
        data,_=inputs({"用户目标":"比较长期投入","已有发言":[],"协作状态":c.view()},
                      dict(id="D1",intent="compare_paths",question="比较先修与长期投入",basis_refs=["A1"]),"比较先修与长期投入")
        self.assertIn("verify_premise",data["允许的后续动作"])
        a=dict(role=L,intent="compare_paths",findings=[],
               learning=dict(summary="两方向共享编程与SQL先修，后端偏深度，数据工程偏广度。",
                             routes=[dict(name="后端开发",cost=dict(hours=35,shortfall=0))],
                             pick=0,budget=dict(weeks=6,weekly=8,available=48,confirmed=[])))
        self.assertIn("共享编程与SQL先修",visible_voice(c,a))
        self.assertNotIn("暂按6周",visible_voice(c,a))

    def test_summary_does_not_need_four_roles(self):
        from jnit.council import synthesize
        h={"用户目标":"解释岗位职责","协作状态":{"decision_refs":["A1F1"],"artifacts":[dict(
            id="A1",role=J,intent="check_requirements",findings=[dict(id="A1F1",statement="原文列明接口设计职责",state="supported")])]}}
        dto=dict(findings=[dict(statement="该样本涉及接口设计",evidence_refs=["A1F1"])],limitations=[])
        with patch("jnit.council.workflow_ask",return_value=dto):reply=synthesize(None,h)
        self.assertEqual(reply.artifact["contributors"],[J])
        self.assertEqual(reply.artifact["status"],"done")

    def test_failed_goal_review_does_not_claim_completion(self):
        c=self.source()
        with patch("jnit.problem_loop.workflow_ask",side_effect=RuntimeError("offline")):
            c.review_goal(None)
        self.assertFalse(c.goal_review["ready"])
        self.assertFalse(c.tasks)



    def test_personal_queries_are_not_limited_by_role_count(self):
        c=self.source();c.has_personal_materials=True
        for i in range(4):
            t=self.request(c,"verify_skill",f"核查资料中第{i}项不同实现")
            self.assertIsNotNone(t)
            t["status"]="done"

    def test_protocol_aliases_preserve_real_requests(self):
        c=self.source()
        t=c.add(dict(intent="verify_premise",question="这个行业前提是否成立",why="影响排序",to=I),"A1")
        self.assertIsNotNone(t)
        self.assertEqual(t["reason"],"影响排序")
        t=c.add(dict(intent="draft_path",details="按更新后的约束缩小阶段范围",reason="超出预算",trigger="收到新证据时"),"A1")
        self.assertIsNotNone(t)
        self.assertEqual(t["trigger"],"new_finding")
        self.assertTrue(c.protocol_repairs)

    def test_rejected_request_cannot_become_completion(self):
        c=self.source()
        dto=dict(ready=True,reason="准备收尾",checks=[dict(id="Q1",question="仍需查证",status="open")],
                 tasks=[dict(intent="unknown",question="查证",reason="影响选择",basis_refs=["A1"])])
        with patch("jnit.problem_loop.workflow_ask",return_value=dto):c.review_goal(None)
        self.assertFalse(c.goal_review["ready"])
        self.assertFalse(any(t["intent"]=="finalize_recommendation" for t in c.tasks.values()))

    def test_missing_old_question_stays_open(self):
        c=self.source();c.goal_questions=[dict(id="Q2",question="长期投入",status="open")]
        dto=dict(ready=True,checks=[dict(id="Q1",question="岗位职责",status="answered",basis_refs=["A1"])],tasks=[])
        with patch("jnit.problem_loop.workflow_ask",return_value=dto):c.review_goal(None)
        self.assertFalse(c.goal_review["ready"])
        self.assertIn("长期投入",c.goal_review["gaps"])

    def test_user_impact_is_local_not_final(self):
        from jnit.publication import is_final_artifact
        self.assertFalse(is_final_artifact(dict(intent="feedback_impact",local_update=True)))
        self.assertFalse(is_final_artifact(dict(intent="revise_candidates",reconciled=True)))

    def test_new_information_invalidates_queued_final(self):
        c=self.source()
        dto=dict(ready=True,checks=[dict(id="Q1",question="职责问题",status="answered",basis_refs=["A1"])],tasks=[])
        c.artifacts[0]["findings"]=[dict(id="A1F1",statement="已比较职责与方向")]
        with patch("jnit.problem_loop.live",return_value=True), patch("jnit.problem_loop.workflow_ask",return_value=dto):c.review_goal(None)
        final=next(iter(c.tasks.values()))
        c.context["location"]="新的地域约束"
        c.ready()
        self.assertEqual(final["status"],"replaced")
        self.assertFalse(c.goal_review["ready"])

    def test_task_text_in_reason_is_recoverable_without_inventing_content(self):
        c=self.source()
        text="根据已更新的方向安排年度阶段目标和里程碑"
        t=c.add(dict(intent="draft_path",reason=text,evidence_refs=["A1"]),"A1")
        self.assertIsNotNone(t)
        self.assertEqual(t["question"],text)
        self.assertEqual(t["basis_refs"],["A1"])
