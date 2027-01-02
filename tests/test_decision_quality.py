"""Cross-stage regressions for the evidence and queue contracts."""
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace

from jnit import job_audit as jd
from jnit.cooperation import Collaboration, J, P, I, L
from jnit.edition import sources
from jnit.learning_catalog import project_kind, repositories
from jnit.model import structured_result
from jnit.personal.workflow import profile_finding
from jnit.problem_loop import review_goal, reconcile_return
from jnit.zhihu import outlook


class DecisionQuality(TestCase):
    def test_distinct_graduation_operators_and_dates(self):
        for desc, candidate, conflict in (
            ("2027届","2028届",True), ("27届及以后","2028届",False),
            ("2027—2028届","28届",False), ("2027届优先","2028届",False),
            ("2026年9月-2027年8月期间毕业","2027年9月毕业",True),
        ):
            hard,checks=[],[]
            jd.graduation_check(dict(cohort=desc),jd.candidate(candidate),hard,checks)
            self.assertEqual(bool(hard),conflict,desc)
            self.assertFalse(checks)

    def test_alternative_group_adjacent_to_sql(self):
        text="熟练使用统计软件（Python，Matlab，R其中一项或多项）和数据库语言（SQL)；掌握Excel优先"
        skills=jd.extract_skills(text,[])
        self.assertEqual(skills["SQL"]["type"],"必需")
        self.assertEqual(skills["Excel"]["type"],"优先")
        self.assertEqual(skills["R"]["alternatives"],["Python","Matlab","R"])
        self.assertEqual(skills["Python"]["type"],"可选")

    def test_nested_examples_do_not_weaken_outer_requirement(self):
        text="熟悉 SQL 与关系型数据库（MySQL/PostgreSQL），理解表结构设计。"
        self.assertEqual(jd.extract_skills(text,[])["SQL"]["type"],"必需")
        self.assertNotIn("SQL",jd.extract_skills("会 MySQL",[dict(name="SQL",quote="会 MySQL")]))
        self.assertEqual(jd.skill_type("熟练掌握至少一种主流编程语言（如Java/Scala/Python）和大数据开发框架","大数据开发框架"),"必需")

    def test_opinions_have_separate_schema_and_may_be_empty(self):
        data=dict(摘要=[dict(id="Z",text="零售企业存在接口成本")])
        row=dict(id="Z",stance="风险",quote="存在接口成本")
        self.assertTrue(structured_result(dict(items=[row]),data,"zhihu.select"))
        self.assertTrue(structured_result(dict(items=[]),data,"zhihu.select"))
        self.assertFalse(structured_result(dict(items=[dict(row,quote="行业大裁员")]),data,"zhihu.select"))
        qs=[dict(angle=k,terms=["零售","数据分析"]) for k in ("neutral","risk","opportunity")]
        self.assertTrue(structured_result(dict(queries=qs),{},"zhihu.plan"))
        self.assertFalse(structured_result(dict(queries=qs[:2]),{},"zhihu.plan"))

    def test_opinion_selects_exact_spans_without_trusting_generated_words(self):
        from jnit.zhihu import select
        page=dict(id="Z",text="某门店把报表交给系统，异常仍由经理复核。",title="门店",date="")
        def answer(*args):
            return dict(items=[dict(id="Z",span=99,stance="风险"),
                               dict(id="Z",span=1,stance="条件",quote="生成的错误文字")])
        result=select(SimpleNamespace(ask_bounded=answer),"影响",[page])
        self.assertEqual(result[0]["quote"],page["text"])

    def test_inference_scope_and_publication(self):
        claim=dict(id="C",status="inferred",provenance="课程掌握约定",quote="数据库设计实验",
                   fact="具有数据库课程基础",scope="exposure")
        self.assertEqual(profile_finding(claim)["state"],"assumed")
        self.assertEqual(profile_finding(dict(claim,scope="contribution"))["state"],"tentative")
        f=dict(id="F",grade="合理推断",basis="课程掌握约定",refs=["C"],claim=claim["fact"])
        rep=dict(sections=[dict(role=P,sources=[],findings=[f])])
        node=dict(state="assumed")
        self.assertIn("合理推断",sources(rep,[],dict(F=node))[0]["text"])
        self.assertFalse(sources(rep,[],dict(F=dict(node,held=True))))

    def test_interim_review_may_add_a_gap_but_not_close(self):
        c=Collaboration("比较不同方向")
        c.refs.add("A1")
        c.artifacts.append(dict(id="A1",role=J,intent="compare_roles",status="done",findings=[]))
        req=dict(intent="verify_skill",question="核实署名",reason="确认申请门槛",basis_refs=["A1"])
        task=c.add(req,"A1")
        self.assertTrue(task)
        with patch("jnit.problem_loop.workflow_ask",return_value=dict(ready=True,
                checks=[dict(id="Q1",question="比较",status="answered",basis_refs=["A1"])])):
            review_goal(c,None,interim=True)
        self.assertFalse(c.goal_review["ready"])
        self.assertEqual(len(c.tasks),1)
        task["status"]="done"
        self.assertIsNone(c.add(dict(req,question="请核查署名"),"A1"))
        self.assertTrue(c.add(dict(req,question="是否有数据清洗的经历"),"A1"))

    def test_optional_expansion_requires_explicit_reason_and_cannot_discard_return(self):
        for protect in (True,False):
            c=Collaboration("哪个方向更合适")
            c.refs.add("A1")
            c.artifacts.append(dict(id="A1",role=J,intent="compare_roles",status="done",findings=[]))
            task=c.add(dict(intent="draft_path",question="写每周练习",reason="扩展",
                            basis_refs=["A1"],trigger="new_finding"),"A1")
            task["feedback_return"]=protect
            value=dict(ready=True,checks=[dict(id="Q1",question="方向",status="answered",basis_refs=["A1"])],
                       defer=[dict(id=task["id"],reason="已给出排序依据，逐周安排可后续再问")])
            c.artifacts[0]["findings"]=[dict(id="A1F1",statement="已比较职责与方向")]
            with patch("jnit.problem_loop.live",return_value=True), patch("jnit.problem_loop.workflow_ask",return_value=value):
                review_goal(c,None,interim=True)
            self.assertEqual(task["status"],"pending" if protect else "replaced")
            self.assertEqual(c.goal_review["ready"],not protect)

    def test_limit_never_retracts_verified_final_or_promotes_an_open_gap(self):
        from jnit.scheduler import limit_outcome
        for budget in (False, True):
            self.assertEqual(limit_outcome([],budget)[0],"completed")
            self.assertEqual(limit_outcome(["有未解决冲突"],budget)[0],"turn_limit")
        self.assertIn("停止线",limit_outcome([],True)[1])

    def test_dispatch_spending_can_stop_before_actor(self):
        from jnit.scheduler import run
        m=SimpleNamespace(calls=[])
        choose=Collaboration.choose
        def spend(c,model):
            model.calls.append(dict(usage=dict(prompt_tokens=700,completion_tokens=300)))
            return choose(c,model)
        with patch.object(Collaboration,"choose",spend),patch("jnit.scheduler.invoke") as invoke:
            result=run(m,"适合什么行业",strategy="dynamic",token_limit=1000)
        invoke.assert_not_called()
        self.assertEqual(result["status"],"turn_limit")
        self.assertEqual(result["coordination"]["tasks"][0]["status"],"pending")

    def test_callback_retains_live_context_across_roles(self):
        arts=[dict(id=str(i),role=k,intent="check",findings=[
              dict(id=k,statement=k,state="supported")]) for i,k in enumerate((J,P,I,L))]
        data=dict(用户目标="长期选择",协作状态=dict(artifacts=arts,decision_refs=[J,P,I]))
        with patch("jnit.problem_loop.workflow_ask",return_value={}) as ask:
            reconcile_return(None,data,dict(role=J,question="核对",basis_refs=["0","1"]))
        packet=ask.call_args.args[3]
        self.assertIn(I,packet["既有有效判断"])
        self.assertNotIn(L,packet["既有有效判断"])

    def test_community_cannot_replace_official_evidence(self):
        artifact=dict(findings=[dict(state="supported",evidence_refs=["W"],quote="企业试点"),
            dict(state="supported",evidence_refs=["Z"],quote="人工复核",statement="个人经验",
                 evidence_type="community_opinion")])
        review=dict(before="有落地",reason="还需人工复核",effect="限定",advice="有条件投入",
                    signal="独立复现率",refs=["W"],opinions=["Z"])
        m=SimpleNamespace(ask_bounded=lambda *args:review)
        self.assertTrue(outlook(m,"前景",artifact))
        review.update(refs=["Z"])
        self.assertIsNone(outlook(m,"前景",artifact))

    def test_existing_comparison_requires_live_support_and_respects_research(self):
        from jnit.problem_loop import reusable_comparison
        c=SimpleNamespace(graph=None,artifacts=[dict(id="A1",role=J,
            findings=[dict(id="F1",quote="SQL要求",state="supported")])])
        task=dict(intent="compare_roles",role=J,basis_refs=["F1"],question="综合已有材料排序")
        with patch("jnit.problem_loop.live",return_value=True):
            self.assertTrue(reusable_comparison(c,task))
            self.assertFalse(reusable_comparison(c,dict(task,question="综合现有材料并补查新样本")))
        with patch("jnit.problem_loop.live",return_value=False):
            self.assertFalse(reusable_comparison(c,task))

    def test_shared_tasks_count_once_but_alternatives_are_not_free(self):
        from tests.test_learning import design
        from jnit.learning import normalize, budget, joint_cost
        plan=normalize(design(),{},budget("两周，每周八小时"))
        self.assertTrue(all(not r["cost"]["shortfall"] for r in plan["routes"]))
        self.assertEqual(joint_cost(plan)["合计小时"],24)
        self.assertFalse(joint_cost(plan)["能否全部完成"])

    def test_clean_citations_preserves_the_sentence(self):
        from jnit.deliverables import public_text
        text=public_text("我采纳A5F3、A5F1和A5F6。SQL 有基础（A5F3、A5F1为待核实线索）。")
        self.assertEqual(text,"我采纳前面的核查结果。SQL 有基础（这些材料为待核实线索）。")

    def test_answer_window_can_overlap_other_work(self):
        from jnit.dialog import Room
        room=Room("选择长期方向")
        room.question_grace_seconds=30
        room.observe(P,dict(cooperative=True,clarify=dict(question="想做研究还是工程？",reason="影响排序")),"")
        room.wait_for_answers(overlap=True)
        self.assertTrue(room.question_started)
        self.assertFalse(room.graced_questions)
        self.assertFalse(room.waited)
        for key in room.question_started:room.question_started[key]-=31
        room.wait_for_answers()
        self.assertTrue(room.graced_questions)
        self.assertLess(room.waited,.05)

    def test_recent_availability_is_distinct_from_past_effort(self):
        from jnit.study_time import budget
        self.assertIn("weeks",budget("最近六周每周可以用八小时")["confirmed"])
        self.assertNotIn("weeks",budget("最近六周每周用了八小时")["confirmed"])

    def test_prerequisite_review_keeps_existing_hours_and_resources(self):
        from tests.test_learning import design
        from jnit.learning import normalize, budget, learning
        goal="准备五周，每周六小时"
        old=normalize(design(),{},budget(goal))
        old.update(resources=[],requested=True)
        def review(stage,*args):
            self.assertEqual(stage,"path.review")
            return dict(answer="先测已有基础。")
        history={"用户目标":goal,"已有发言":[dict(artifact=dict(learning=old))]}
        r=learning(SimpleNamespace(ask_bounded=review),"复核先修要求",history,
                   dict(id="D1",intent="check_prerequisites",cooperative=True))
        new=r.artifact["learning"]
        self.assertEqual(old["routes"],new["routes"])
        self.assertIn("先测已有基础",r.answer)
        self.assertNotIn("search_trace",r.artifact)

    def test_scope_cut_preserves_checks_and_records_tradeoff(self):
        from tests.test_learning import design
        from jnit.learning import normalize, budget, reduce_open_scope
        plan=normalize(design(),{},budget("一周，每周八小时"))
        self.assertTrue(plan["routes"][0]["cost"]["shortfall"])
        item=dict(name="最小演示",hours=[0,1,.5,.25],output="录屏与断言",gate="预期与实际一致",fail="重测")
        revision=dict(routes=[dict(tasks=[item],deferred="暂缓部署")])
        reduce_open_scope(SimpleNamespace(ask_bounded=lambda *args:revision),plan,"减少范围")
        self.assertFalse(plan["routes"][0]["cost"]["shortfall"])
        self.assertTrue(plan["routes"][0]["cost"]["components"][2])
        self.assertIn("暂缓部署",plan["changes"][-1])
        self.assertEqual(plan["routes"][0]["name"],"最小演示")
        self.assertIn("录屏与断言",plan["routes"][0]["project"])
        self.assertIn("暂缓部署",plan["summary"])

    def test_project_types_depend_on_need(self):
        self.assertEqual(project_kind("部署与模块设计"),"完整工程")
        self.assertEqual(project_kind("作品集"),"作品参考")
        self.assertEqual(project_kind("分组统计"),"专项练习")
        r=dict(full_name="org/python-exercises",html_url="https://github.com/org/python-exercises",
               description="Collection of Python exercises",stargazers_count=10000)
        self.assertFalse(list(repositories([r],"Python","完整工程")))
        book=dict(full_name="org/filters-in-python",html_url="https://github.com/org/filters-in-python",
                  description="Kalman filter book with examples and exercises",stargazers_count=50000)
        self.assertFalse(list(repositories([book],"Python")))
