import unittest
from unittest.mock import patch
from jnit.revisions import instruction,suppress,update_plan,protected
from jnit.dialog import classify, Room
from jnit.proof import I,J,L,P
from jnit.capabilities import upgrade,cost_statement
from jnit.agenda import Agenda
from jnit.gap_review import coverage,probe
from jnit.live import enqueue
from jnit.learning import budget,compute

class EvidenceReview(unittest.TestCase):
    def test_scope_by_file_and_alias(self):
        box=Room("比较推荐系统和智能体")
        box.ask(L,"shared","格物 RAG 和 JobNavigator-IT 中哪些模块是你写的？","分工")
        box.ask(P,"pref","你更希望优先投递推荐系统方向还是智能体？","偏好")
        box.ask(P,"rag","格物 RAG 有运行日志吗？","确认")
        box.submit("推荐系统项目代码找不到，先不考虑这个项目")
        c=Agenda(box.goal,0,"quality")
        graph=c.graph
        facts=[]
        for i,folder in enumerate(["01_项目_职位推荐JobNavigator","02_项目_格物RAG","04_课程_工程算法"]):
            k="A1F"+str(i+1)
            source="D"+str(i)
            graph.page(dict(id=source,path="dataset/"+folder+"/code.py",text="pipeline 召回排序实现"))
            graph.nodes[k]=dict(id=k,role=P,kind="judgment",statement="文件中有召回排序实现",state="supported",
                                source=source,quote="pipeline 召回排序实现",refs=[source])
            c.refs.add(k)
            facts.append(dict(id=k,statement="文件中有召回排序实现",state="supported",evidence_refs=[source]))
        c.artifacts=[dict(role=P,id="A1",intent="profile_overview",findings=facts)]
        enqueue(c,box,box.take())
        self.assertEqual(box.receipts[-1]["retired"],["A1F1"])
        self.assertEqual(graph.trace("A1F2"),["D1"])
        self.assertEqual(box.items["shared"]["status"],"skipped")
        self.assertEqual(box.items["pref"]["status"],"open")
        self.assertEqual(box.items["rag"]["status"],"open")
        self.assertTrue(suppress(box.receipts,"能补充 JobNavigator 的代码吗？"))

    def test_plan_resolution_has_no_incidental_quote(self):
        c=Agenda("实习",0,"quality")
        g=c.graph
        g.page(dict(id="S1",text="项目 FastAPI 后端与 Vue 前端分离"))
        c.refs.update(["S1","A1F1"])
        g.nodes["A1F1"]=dict(id="A1F1",kind="judgment",role=L,statement="正常用例与异常用例均要通过",
            plan_spec=dict(version="v1",kind="L08",text="正常用例与异常用例均要通过"),state="assumed",refs=["S1"])
        g.issue("A1F1",J,"项目是否已经通过？","避免误判",["S1"])
        c.add_checks()
        task=next(iter(c.tasks.values()))
        with patch("jnit.proof.workflow_ask",side_effect=AssertionError("应先核对原计划")):
            reply=g.resolve(None,task)
        c.ingest(task,reply,2)
        self.assertEqual(g.trace("A2F1"),["plan:A2F1"])
        self.assertEqual(g.issues[0]["basis"],"plan:A1F1")
        self.assertEqual(g.issues[0]["status"],"resolved")
        self.assertFalse(g.nodes["A2F1"].get("quote"))
        self.assertIn("尚不能证明",g.nodes["A2F1"]["statement"])

    def test_job_claims_need_matching_excerpt(self):
        from jnit.proof import role_gaps
        for text in ["该岗职责含信号建设","需有相关项目经验","技能列为加分项"]:
            self.assertTrue(role_gaps(text,"本科及以上学历，在读。"))
        self.assertFalse(role_gaps("技能列为加分项","有相关开发经验的候选人优先"))
        self.assertFalse(role_gaps("该岗要求本科","本科及以上学历，在读。"))

    def test_manual_product_is_not_a_recommendation_algorithm(self):
        c=Agenda("比较推荐系统和智能体",0,"quality")
        c.graph.page(dict(id="D",title="商品推荐",text="由客服手动选品"))
        c.graph.nodes["A1F1"]=dict(id="A1F1",kind="judgment",role=I,statement="商品推荐由客服手动选品",state="supported",refs=["D"],source="D",quote="由客服手动选品")
        self.assertFalse(coverage(c)["推荐系统"][I])

    def test_attribution_and_learning_targets(self):
        for s in ("本人实现证据缺，缺少材料不等于能力不足。","但本人实现证据仍缺，故暂列备选。",
                  "两方向均需说清本人负责部分与团队部分。","本人实现的证据仍然不足。"):
            self.assertFalse(upgrade(s),s)
        self.assertTrue(upgrade("本人实现证据缺，但本人独立完成了检索模块。"))

    def test_remove_inherited_evidence_from_shared_tasks(self):
        from jnit.revisions import update_plan
        from unittest.mock import patch
        plan=dict(shared=[dict(id="T1",gate="能复现课程实验三的矩阵分解结果，并解释 JobNavigator 的情况。",
                    refs=["A1F1","A7F1"])],routes=[],budget={},skills=[dict(name="评测",why="JobNavigator 答辩",refs=["A7F1"])])
        with patch("jnit.learning.reprice",side_effect=lambda p,b:p):
            new=update_plan(plan,[dict(kind="exclude",topic="推荐系统",project_aliases=["JobNavigator"],retired=["A7F1"])])
        self.assertEqual(new["shared"][0]["refs"],["A1F1"])
        self.assertIn("矩阵分解",new["shared"][0]["gate"])
        self.assertNotIn("JobNavigator",str(new))
        self.assertIn("JobNavigator",str(plan))

    def test_job_board_is_not_product_source(self):
        c=Agenda("我想比较推荐系统和智能体",0,"quality")
        g=c.graph
        g.page(dict(id="S",url="https://www.liepin.com/a/123.shtml",title="推荐算法工程师",text="大模型推荐岗要求推荐系统基础"))
        g.nodes["A1F1"]=dict(id="A1F1",kind="judgment",state="supported",role=I,product="I09",refs=["S"],source="S",
                 statement="大模型推荐岗要求推荐系统基础",quote="大模型推荐岗要求推荐系统基础")
        self.assertTrue(all(not row[I] for row in coverage(c).values()))

    def test_waiver_does_not_strengthen_prior_abstention(self):
        from jnit.gap_review import bind
        c=Agenda("比较推荐系统与智能体",0,"quality")
        c.scoped=True
        c.active_scopes=[dict(id="U1",kind="exclude",topic="推荐系统",prior_unranked=True)]
        a=dict(intent="feedback_impact",findings=[dict(id="A2F1",statement="主选智能体，备选推荐系统。",evidence_refs=[])])
        c.graph.nodes["A2F1"]=dict(id="A2F1",role=J,kind="judgment",state="assumed")
        bind(c,a)
        self.assertIn("暂不排序",a["findings"][0]["statement"])
        self.assertIn("U1",c.graph.nodes["A2F1"]["conditions"])

    def test_meaning(self):
        for t in ["推荐系统的部分我好像找不到代码了，可以先不管这个部分",
                  "用户自述推荐系统部分代码已找不到，同意暂不纳入评估；当前仅剩格物RAG自述，仍缺模块与测试结果。"]:
            self.assertEqual(classify(t),("exclude",P))
            self.assertEqual(instruction(t)["topic"],"推荐系统")
        for t,k in [("请取消推荐系统方向","remove_direction"),("先不考虑推荐系统，想试试智能体","remove_direction"),
                    ("别再问推荐系统的代码","mute"),("恢复评估推荐系统","restore"),("我更喜欢推荐算法","preference")]:
            self.assertEqual(classify(t)[0],k)
        self.assertEqual(classify("为什么你不考虑推荐系统？")[0],"question")
        self.assertTrue(protected("推荐系统","项目召回排序实测结果"))
        self.assertFalse(protected("推荐系统","课程要求实现推荐系统"))

    def test_open_questions(self):
        box=Room("比较推荐系统与智能体")
        box.ask(P,"a","推荐系统项目的名称是什么？","核对项目")
        box.submit("推荐系统的代码找不到，可以先不管这个部分")
        self.assertEqual(box.items["a"]["status"],"skipped")
        self.assertTrue(suppress(box.receipts,"推荐系统项目分工？"))
        self.assertFalse(suppress(box.receipts,"RAG 的单测通过了吗？"))
        box.submit("恢复评估推荐系统")
        self.assertFalse(suppress(box.receipts,"推荐系统项目分工？"))

    def test_dispatch(self):
        box=Room("比较推荐系统与智能体")
        box.submit("推荐系统的代码找不到，可以先不管这个部分")
        c=Agenda(box.goal,0,"quality")
        c.artifacts=[dict(role=L,id="A1",intent="draft_path",findings=[],learning=dict(budget=budget("4周每周8小时"),routes=[{}]))]
        enqueue(c,box,box.take())
        self.assertEqual([t["role"]for t in c.tasks.values()],[P,L,J])
        self.assertEqual(box.receipts[-1]["preserved"],[])

    def test_anonymous_declaration(self):
        for s in ["这是项目结果报告，不是本人独立实现证据。","仅有课程实验要求，缺本人实现代码与运行结果",
                  "关键差距是缺本人实现代码、实验结果，但本人负责评估部分仅为材料自述。",
                  "本人负责评估部分仅为材料自述，缺本人实现代码与运行结果。",
                  "无本人实现与运行结果，不能证明已掌握。","缺本人实现代码与运行结果，不能证明已掌握。"]:
            self.assertFalse(upgrade(s),s)
        for s in ["本人实现了完整系统。","学校未出证明，但本人独立完成推荐算法。",
                  "无本人实现记录，但本人负责评估。"]:
            self.assertTrue(upgrade(s),s)

    def test_gap(self):
        c=Agenda("比较推荐系统与智能体",0,"quality")
        c.managed=True
        c.artifacts=[dict(id="A1",role=I,intent="verify_premise",findings=[])]
        c.refs.add("A1")
        c.graph.page(dict(id="S1",text="商品推荐系统用于购物车",title="商品推荐系统"))
        c.graph.nodes["A1F1"]=dict(kind="judgment",role=I,product="I03",statement="商品推荐系统用于购物车",
                          source="S1",quote="商品推荐系统用于购物车",state="supported",refs=["S1"])
        self.assertEqual(coverage(c)["推荐系统"][I],["A1F1"])
        self.assertTrue(probe(c))
        self.assertEqual(list(c.tasks.values())[0]["probe"],["智能体"])
        self.assertFalse(probe(c))

    def test_batch(self):
        c=Agenda("实习",0,"quality")
        g=c.graph
        g.page(dict(id="S",title="技术实习",text="技术实习要求掌握Python和SQL，熟悉测试。"))
        c.refs.add("S")
        for tid in ("A1F1","A1F2"):
            g.nodes[tid]=dict(id=tid,kind="judgment",statement="技术实习要求掌握Python和SQL",state="supported",role=J,refs=["S"])
            g.issue(tid,"程序","待核","影响资格",["S"])
        c.add_checks()
        self.assertEqual(len(c.tasks),1)
        t=next(iter(c.tasks.values()))
        values=[dict(id="Q1",decision="保留",statement="技术实习要求掌握Python和SQL",quote="技术实习要求掌握Python和SQL"),
                dict(id="Q2",decision="待核",statement="",quote="")]
        with patch("jnit.proof.workflow_ask",return_value=dict(results=values)) as ask:
            rep=g.resolve(None,t)
            self.assertEqual(ask.call_count,1)
        c.ingest(t,rep,2)
        self.assertEqual([q["decision"]for q in g.issues],["保留","待核"])
        self.assertFalse(g.pending())

    def test_mention(self):
        b=Room("比较推荐系统与智能体")
        e=b.submit("依据是什么",I,mention_trace=dict(client_id="a"*32,input="typed"))
        self.assertEqual(e["delivery"]["client_id"],"a"*32)
        self.assertEqual(e["target"],I)
        c=Agenda(b.goal,0,"quality")
        c.opening(P)
        enqueue(c,b,b.take())
        self.assertEqual(c.choose(None)["role"],I)

    def test_scope_does_not_suppress_retrieval(self):
        self.assertFalse(protected("推荐系统","格物RAG的向量召回与重排服务"))
        self.assertTrue(protected("推荐系统","推荐系统项目模型的精排指标"))
        self.assertFalse(upgrade("验收要求他人按说明跑通测试并指出本人负责模块。不能作为本人独立交付证据。"))

    def test_boundary_is_not_proof(self):
        from jnit.publication import project_recommendation
        c=Agenda("方向选择",0,"quality");g=c.graph
        g.nodes["U"]=dict(kind="constraint",refs=[],state="given")
        g.nodes["A1F1"]=dict(kind="boundary",refs=["U"],state="assumed")
        g.nodes["A2F1"]=dict(kind="judgment",role=J,source="S",quote="岗位要求测试",refs=["S"],state="supported")
        g.nodes["A3F1"]=dict(kind="judgment",refs=["A1F1"],state="assumed")
        g.nodes["A3F2"]=dict(kind="judgment",refs=["A1F1","A2F1"],state="assumed")
        a=dict(findings=[dict(id=k,evidence_refs=g.nodes[k]["refs"],statement="建议查岗") for k in ("A3F1","A3F2")])
        project_recommendation(g,a)
        self.assertEqual(a["publication"]["omitted"],["A3F1"])
        self.assertEqual(g.trace("A3F2"),["S"])

    def test_no_old_challenges(self):
        c=Agenda("岗位咨询",0,"quality");g=c.graph
        for n in (1,2):
            ident=f"A{n}Fcost"
            g.nodes[ident]=dict(id=ident,kind="judgment",role=J,state="assumed",statement="总工时",refs=["x"])
        with patch("jnit.proof.workflow_ask",return_value=dict(challenges=[])):
            got=g.inspect(None,L,3)
        self.assertEqual(got["inspected"],["A2Fcost"])

    def test_compare_does_not_credit_unverified_ownership(self):
        from jnit.gap_review import comparison_cards
        c=Agenda("比较推荐系统与智能体",0,"quality"); g=c.graph
        for role,k in ((J,"A1F1"),(P,"A2F1"),(I,"A3F1")):
            g.nodes[k]=dict(id=k,kind="judgment",source="S",quote="推荐系统样例",role=role,state="supported",statement="推荐系统样例",refs=["S"],product="I03" if role==I else None)
        x=dict(id="A4",role=J,intent="revise_candidates",findings=[])
        g.nodes["A4"]=dict(kind="artifact",refs=[])
        comparison_cards(c,x)
        self.assertEqual({f["assembled"] for f in x["findings"]},{"行业场景","岗位与个人材料"})
        self.assertIn("不足以证明",x["findings"][-1]["statement"])
