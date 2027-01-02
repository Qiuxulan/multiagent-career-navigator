"""Business regressions for the issue-driven workbench."""
import unittest
from jnit.agenda_memory import compact, equivalent
from jnit.capabilities import upgrade
from jnit.delivery_b import compose,prose
from jnit.dialog import classify
from jnit.job_audit import graduation,skill_type
from jnit.learning import compatible,stages,reuse_resources
from jnit.routing import resolve
from jnit.live import public_answer
from jnit.model import structured_result


class Candidate:
    delivery_enabled=True
    intent_router=True
    def __init__(self,**kwargs):
        self.result=kwargs
        self.stages=[]

    def ask_bounded(self,stage,prompt,data,short):
        self.stages.append(stage)
        return self.result


class Workbench(unittest.TestCase):
    def test_secondary_answer_uses_evidence_not_previous_speech(self):
        from jnit.live import execute
        from unittest.mock import patch
        t=dict(event="U1",op="respond",kind="question",role="学习规划",question="方向要不要换？",cooperative=True)
        def item(i,intent):
            return dict(role="职业匹配",intent=intent,event="U1",
                        findings=[dict(id=i,statement=i,state="supported")])
        state=dict(artifacts=[item("A1F1","compare_roles"),item("A2F1","feedback_respond")],
                   decision_refs=["A1F1","A2F1"])
        h=dict(用户目标=t["question"],补充条件="",协作状态=state)
        with patch("jnit.live.workflow_ask",return_value=dict(answer="A1F1",refs=["A1F1","A2F1"])) as ask:
            out=execute(Candidate(),t,h,None)
        data=ask.call_args.args[3]
        self.assertEqual(data["同一提问已回应的顾问"],["职业匹配"])
        self.assertEqual([f[0] for f in data["已知依据"]],["A1F1"])
        self.assertEqual(out.artifact["findings"][0]["evidence_refs"],["U1","A1F1"])

    def test_extend_without_replacing_or_charging_the_current_work(self):
        from jnit.learning import follow_on_only,extend_stages,remove_old_calendar
        plan=dict(shared=[],pick=0,changes=[],budget={"weeks":5},milestones=[dict(stage="第5周",result="交付",switch="暂缓")],
                  routes=[dict(name="工程",project="查询",tasks=[dict(output="脚本")],cost={"shortfall":0})])
        d=dict(cooperative=True,intent="draft_path")
        self.assertTrue(follow_on_only(plan,plan["budget"],d,"衔接毕业后的长期规划"))
        self.assertFalse(follow_on_only(plan,{"weeks":4},d,"衔接毕业后的长期规划"))
        self.assertFalse(follow_on_only(plan,plan["budget"],d,"重排本期并衔接毕业后"))
        m=Candidate(milestones=[dict(stage="毕业后",result="模拟上线",switch="补测")])
        self.assertTrue(extend_stages(m,plan,"衔接毕业后"))
        self.assertEqual(m.stages,["path.review"])
        self.assertEqual(len(plan["milestones"]),2)
        self.assertEqual(plan["routes"][0]["tasks"],[dict(output="脚本")])
        remove_old_calendar(plan)
        self.assertEqual([r["stage"] for r in plan["milestones"]],["毕业后"])
        self.assertFalse(extend_stages(Candidate(),plan,"衔接毕业后"))

    def test_modality_cannot_be_merged_by_fuzzy_text_matching(self):
        prefix="请查阅目标岗位的资格限制并判断数据建模实践经验"
        self.assertFalse(equivalent(prefix+"是否必需",prefix+"是否优先"))
        self.assertFalse(equivalent(prefix+"是否可选",prefix+"是否必需"))

    def route(self,text,**kw):
        kind,owner=classify(text)
        return resolve(Candidate(**kw),dict(kind=kind,owner=owner,text=text),"比较技术方向",[])

    def test_market_horizon_not_budget(self):
        for action in ("question","lookup","horizon"):
            result=self.route("如果花几年时间准备，毕业时就业市场会变吗？",kind=action,owner="行业分析")
            self.assertEqual(result["owner"],"行业分析")
            self.assertEqual(result["model_candidate"]["kind"],action)
            self.assertFalse(result["simulation"])

    def test_personal_authorship_not_eligibility(self):
        result=self.route("同学帮助过我，是否影响对我能力的判断？",kind="question",owner="职业匹配")
        self.assertEqual(result["owner"],"个人分析")
        self.assertTrue(result["override"])

    def test_simulation_no_write(self):
        result=self.route("假设只剩四周每周六小时，先不改计划",kind="time",owner="学习规划")
        self.assertEqual(result["kind"],"question")

    def test_change_and_question_have_distinct_owners(self):
        result=self.route("现在确定每周只能投入五小时。市场前景怎么样？",kind="question",owner="行业分析")
        self.assertEqual((result["kind"],result["secondary"]),("time","行业分析"))

    def test_attribution(self):
        self.assertFalse(upgrade("你负责哪部分？"))
        self.assertFalse(upgrade("你是否负责这个模块？"))
        self.assertTrue(upgrade("你负责训练模型。"))
        self.assertEqual(public_answer("企业已开始试点。你负责训练模型。","学习规划",["x"],[]),"企业已开始试点。")

    def test_market_reuse_needs_primary_sources(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from jnit.agenda_memory import reuse_decision
        a=dict(role="行业分析",task_id="a",findings=[dict(id="x",statement="方向性意见",state="assumed")])
        c=SimpleNamespace(artifacts=[a],graph=None,tasks={})
        t=dict(role="行业分析",intent="assess_risk",reason="选择",question="市场变化",basis_refs=[])
        m=Candidate(decision="covered",refs=["x"],reason="有结论",missing="")
        with patch('jnit.capabilities.live',return_value=True):
            reuse_decision(c,m,t)
            self.assertFalse(t.get("reuse_evidence"))
            self.assertFalse(m.stages)
            a["findings"][0].update(state="supported",quote="公开原文",evidence_type="community_opinion")
            reuse_decision(c,m,t)
            self.assertFalse(t.get("reuse_evidence"))
            a["findings"][0].update(evidence_type="survey")
            m.result["missing"]="尚缺同口径数据"
            reuse_decision(c,m,t)
            self.assertFalse(t.get("reuse_evidence"))
            m.result["missing"]=""
            reuse_decision(c,m,t)
            self.assertTrue(t.get("reuse_evidence"))

    def test_scope(self):
        self.assertFalse(equivalent("应届岗位可以投吗","社招岗位可以投吗"))
        self.assertTrue(equivalent("请核实是否有独立实现记录","确认有独立实现记录"))
        self.assertFalse(equivalent("2027届岗位","2028届岗位"))

    def test_advisor_work_has_no_student_cost(self):
        from jnit.learning import separate_advice
        task=lambda title:dict(id=title,name=title,output=title,gate="实际成果",minutes=[0,60,0,0])
        p=dict(reviews=[],shared=[task("阶段安排表")],routes=[dict(tasks=[task("实现查询功能"),task("职业规划路线图")])],
               budget=dict(weekly=6,weeks=4,available=24,reserve=20))
        separate_advice(p)
        self.assertEqual(p["routes"][0]["cost"]["net_minutes"],60)
        self.assertEqual(len(p["milestones"]),2)
        self.assertEqual(len(p["routes"][0]["tasks"]),1)

    def test_stage_not_lost(self):
        items=[dict(id=f"F{i}",text=str(i)*500,product="L03") for i in range(1,9)]
        items[3]["product"]="L08"
        items[6]["product"]="L06"
        arts=[dict(role="学习规划",task="finalize_plan",findings=items)]
        result=compact(arts,[])
        self.assertIn("F4",result["visible"])
        self.assertIn("F7",result["visible"])
        self.assertEqual(len(items[3]["text"]),500)
        self.assertIn("F8",result["omitted"])

    def test_learning_update(self):
        t=dict(name="提取JD",output="岗位条件",gate="核对JD")
        self.assertFalse(compatible(t,dict(gate="实现RRF并对照")))
        self.assertEqual(len(stages(dict(milestones=[{},dict(stage="本科",result="原型",switch="无用户反馈")]))),1)

    def test_retain_resource_on_gate_change(self):
        t=dict(name="测试",id="a",output="脚本")
        p=dict(pick=0,shared=[],routes=[dict(tasks=[t])],resources=[dict(task_id="a",id="x")],resource_sources=[dict(id="x")])
        q=dict(p,routes=[dict(tasks=[dict(t,gate="新测试")])],resources=[])
        reuse_resources(p,q,["key"])
        self.assertEqual(q["resource_sources"],[dict(id="x")])
        self.assertEqual(q["resources"][0]["id"],"x")

    def test_jobs(self):
        self.assertEqual(skill_type("熟练 SQL，Python 优先","Python"),"优先")
        self.assertEqual(skill_type("Python 非必需","Python"),"可选")
        self.assertEqual(skill_type("掌握 Python 或 Java","Python"),"可选")
        self.assertEqual(skill_type("熟练掌握 SQL","SQL"),"必需")
        self.assertTrue(graduation("毕业时间为2026年9月至2027年8月").get("window"))

    def test_formal_is_generated_after_delivery_only(self):
        m=Candidate(pages=[dict(sections=[dict(title="评估",body="证据有限",refs=["T1F1","bad"])])]*3)
        r=dict(goal="核查分工",status="turn_limit",report={},mode="single")
        rows=[dict(turn=1,role="个人分析",answer="证据有限",artifact=dict(findings=[dict(statement="项目经历",state="supported")]))]
        compose(m,r,rows)
        self.assertEqual(m.stages,[])
        r["status"]="single_completed"
        compose(m,r,rows)
        self.assertEqual(m.stages,["report.compose"])
        self.assertEqual(r["report"]["formal"]["pages"][0]["sections"][0]["refs"],["T1F1"])

    def test_bad_report_does_not_destroy_work(self):
        r=dict(goal="评估",status="single_completed",report=dict(sections=["existing"]),mode="single")
        compose(Candidate(),r,[dict(turn=1,role="个人分析",answer="部分结论",artifact={})])
        self.assertIn("writing_error",r["report"])
        self.assertEqual(r["report"]["sections"],["existing"])

    def test_clean(self):
        self.assertEqual(prose("**项目**（A1F3）有记录。"),"项目有记录。")
        self.assertFalse(structured_result(dict(items="坏值"),{"摘要":[]},"zhihu.select"))
