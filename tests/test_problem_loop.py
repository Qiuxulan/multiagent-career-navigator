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

    def test_personal_verify_skill_blocked_without_materials_and_merged_or_capped(self):
        c=self.source()
        c.has_personal_materials=False
        self.assertIsNone(self.request(c,"verify_skill","核查是否会Docker"))
        self.assertEqual(c.proposals[-1]["status"],"拒绝")

        c2=self.source()
        c2.has_personal_materials=True
        t1=self.request(c2,"verify_skill","核查SQL去重实现")
        t2=self.request(c2,"verify_skill","核查订单统计脚本")
        self.assertEqual(t1["id"],t2["id"])
        self.assertIn("订单统计脚本",t1["question"])
        t1["status"]="done"
        t3=self.request(c2,"verify_skill","核查并发异常测试")
        self.assertIsNotNone(t3)
        t3["status"]="done"
        # Third autonomous verify_skill is rejected so missing skills go to learning diagnostics.
        self.assertIsNone(self.request(c2,"verify_skill","核查是否会Spark"))
        self.assertEqual(c2.proposals[-1]["status"],"拒绝")

    def test_no_forced_roles_or_learning_plan(self):
        c=self.source()
        c.fill()
        self.assertFalse(c.tasks)
        self.assertEqual(c.ready(),[])
        self.assertFalse(any(t.get("op")=="exchange" for t in c.tasks.values()))

    def test_goal_review_can_finish_without_learning_plan(self):
        c=self.source()
        with patch("jnit.problem_loop.workflow_ask",return_value=dict(ready=True,reason="已回答职责问题",tasks=[])):
            c.review_goal(None)
        self.assertTrue(c.goal_review["ready"])
        self.assertEqual([t["intent"] for t in c.tasks.values()],["finalize_recommendation"])
        self.assertFalse(any(t["role"]==L for t in c.tasks.values()))

    def test_comprehensive_goal_enforces_business_closure_not_fake_turns(self):
        from jnit.problem_loop import closure_gaps, is_narrow_goal
        narrow_goal="行业前景分析：AI编程影响哪些任务？这次只回答行业问题，不需要个人画像、岗位投递建议或学习计划。"
        self.assertTrue(is_narrow_goal(narrow_goal))
        full_goal="我在准备数据分析和数据工程实习，结合我的项目比较更适合先投哪边，找真实岗位和业务案例，制定4周每周6小时的学习与实践方案。"
        self.assertFalse(is_narrow_goal(full_goal))
        c=Collaboration(full_goal)
        c.refs.update({"A1","A2","A3","A4"})
        c.artifacts=[
            dict(id="A1",role=P,intent="profile_overview",status="done",findings=[]),
            dict(id="A2",role=J,intent="compare_roles",status="done",findings=[]),
        ]
        # Missing industry verification & learning cost assessment.
        keys=[u["key"] for u in closure_gaps(c)]
        self.assertIn("industry_verify",keys)
        self.assertIn("learning_cost",keys)
        # Even if frontier model prematurely says ready=True, business closure schedules next gap.
        with patch("jnit.problem_loop.workflow_ask",return_value=dict(ready=True,reason="够用了",tasks=[])):
            c.review_goal(None)
        self.assertFalse(c.goal_review["ready"])
        self.assertEqual(next(iter(c.tasks.values()))["intent"],"verify_premise")

        # After industry, learning draft plan exists -> requires cross-audit before synthesis.
        c2=Collaboration(full_goal)
        c2.refs.update({"A1","A2","A3","A4"})
        c2.artifacts=[
            dict(id="A1",role=P,intent="profile_overview",status="done",findings=[]),
            dict(id="A2",role=J,intent="compare_roles",status="done",findings=[]),
            dict(id="A3",role=I,intent="verify_premise",status="done",findings=[]),
            dict(id="A4",role=L,intent="draft_path",status="done",findings=[],
                 learning=dict(routes=[dict(name="数据分析",cost=dict(hours=20,shortfall=0))],pick=0,budget=dict(weeks=4,weekly=6,available=24))),
        ]
        self.assertEqual([u["key"] for u in closure_gaps(c2)],["audit_fit"])

        # After audit flags needs_revision=True -> requires revise_path before synthesis.
        c2.refs.add("A5")
        c2.artifacts.append(dict(id="A5",role=J,intent="audit_fit",status="done",findings=[],audited=True,needs_revision=True))
        self.assertEqual([u["key"] for u in closure_gaps(c2)],["revise_after_audit"])

        # After revise_path closes it -> zero closure gaps!
        c2.refs.add("A6")
        c2.artifacts.append(dict(id="A6",role=L,intent="revise_path",status="done",findings=[],
                                 learning=c2.artifacts[3]["learning"]))
        # Only audit_fit ran before revise_path; post-revise plan already passed via done_keys or audit.
        c2.tasks["D_audit"]=dict(id="D_audit",role=J,intent="audit_fit",status="done",closure_key="audit_fit",depends_on=[])
        self.assertEqual(closure_gaps(c2),[])

    def test_goal_review_caps_frontier_expansions_and_converges(self):
        from jnit.problem_loop import MAX_FRONTIER_EXPANSIONS
        self.assertEqual(MAX_FRONTIER_EXPANSIONS,8)
        c=self.source()
        c.frontier_expansions=MAX_FRONTIER_EXPANSIONS
        with patch("jnit.problem_loop.workflow_ask") as mocked:
            c.review_goal(None)
        mocked.assert_not_called()
        self.assertTrue(c.goal_review["ready"])
        self.assertEqual([t["intent"] for t in c.tasks.values()],["finalize_recommendation"])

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

    def test_reconciled_revise_candidates_is_not_mistaken_for_final_synthesis(self):
        from jnit.goal_loop import current
        from jnit.publication import is_final_artifact
        from jnit.problem_loop import closure_gaps
        from jnit.council import synthesize
        goal="我在准备数据分析和数据工程实习，结合我的项目比较更适合先投哪边，核查岗位要求和企业案例，制定4周每周6小时学习方案。"
        c=Collaboration(goal)
        c.refs.update({"A1","A2","A3","A4","A5"})
        c.artifacts=[
            dict(id="A1",role=P,intent="profile_overview",status="done",findings=[]),
            dict(id="A2",role=J,intent="compare_roles",status="done",findings=[]),
            dict(id="A3",role=I,intent="verify_premise",status="done",findings=[]),
            dict(id="A4",role=L,intent="revise_path",status="done",findings=[],
                 learning=dict(routes=[dict(name="数据分析",cost=dict(hours=20,shortfall=0))],pick=0,budget=dict(weeks=4,weekly=6,available=24))),
            dict(id="A5",role=J,intent="revise_candidates",status="done",reconciled=True,
                 findings=[dict(id="A5F1",statement="结合成本与案例，数据分析优先",state="assumed")]),
        ]
        self.assertFalse(is_final_artifact(c.artifacts[-1]))
        _,final=current(c)
        self.assertIsNone(final)
        # Reconciled revise_candidates does NOT skip cross-role audit_fit or final synthesis.
        self.assertEqual([u["key"] for u in closure_gaps(c)],["audit_fit"])
        # And synthesize() includes reconciled revise_candidates findings instead of filtering them out.
        h={"用户目标":goal,"协作状态":{"decision_refs":["A5F1"],"artifacts":c.artifacts}}
        dto=dict(findings=[dict(statement="数据分析优先，数据工程观察",evidence_refs=["A5F1"])],limitations=[])
        with patch("jnit.council.workflow_ask",return_value=dto):
            rep=synthesize(None,h)
        self.assertEqual(rep.artifact["status"],"done")
        self.assertEqual(rep.artifact["contributors"],[J])
        # Closure-scheduled revise_candidates must NOT become a joint synthesis turn.
        c3=Collaboration(goal)
        c3.refs.add("A1")
        t=c3.add(dict(intent="revise_candidates",question="核对行业返还",reason="修订排序",
                      trigger="new_finding",basis_refs=["A1"]),"问题缺口")
        chosen=c3.choose(None)
        self.assertEqual(chosen["id"],t["id"])
        self.assertFalse(chosen["joint"])

    def test_post_closure_converges_instead_of_spinning_forever(self):
        goal="我在准备数据分析和数据工程实习，结合我的项目比较更适合先投哪边，核查岗位要求和企业案例，制定4周每周6小时学习方案。"
        c=Collaboration(goal)
        c.refs.update({"A1","A2","A3","A4","A5","A6"})
        plan_stub=dict(routes=[dict(name="数据分析",cost=dict(hours=24,shortfall=0))],pick=0,budget=dict(weeks=4,weekly=6,available=24))
        c.artifacts=[
            dict(id="A1",role=P,intent="profile_overview",status="done",findings=[]),
            dict(id="A2",role=J,intent="compare_roles",status="done",findings=[]),
            dict(id="A3",role=I,intent="verify_premise",status="done",findings=[]),
            dict(id="A4",role=L,intent="draft_path",status="done",findings=[],learning=plan_stub),
            dict(id="A5",role=J,intent="audit_fit",status="done",findings=[],audited=True,needs_revision=True),
            dict(id="A6",role=L,intent="revise_path",status="done",findings=[],learning=plan_stub),
        ]
        c.post_closure_expansions=1
        with patch("jnit.problem_loop.workflow_ask") as mocked:
            c.review_goal(None)
        mocked.assert_not_called()
        self.assertTrue(c.goal_review["ready"])
        self.assertEqual([t["intent"] for t in c.tasks.values()],["finalize_recommendation"])
