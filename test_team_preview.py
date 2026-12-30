import unittest
from types import SimpleNamespace
from jnit.dialog import classify, Room
from jnit.discourse import peer_probe
from jnit.routing import resolve
from jnit.council import preference
from jnit.edition import schedule, review_points, reading_link
from jnit.goal_loop import attach_declaration
from jnit.live import declaration_only
from jnit.proof import P,J,I,L
from jnit.site_search import make_plan

class Router:
    intent_router=True
    def __init__(self,**reply):
        self.calls=[]
        self.reply=reply
    def ask_bounded(self,stage,system,data,small):
        self.data=data
        self.calls.append(dict(stage=stage,seconds=1.5,usage={"total_tokens":122}))
        return self.reply

class Preview(unittest.TestCase):
    def test_intent_boundaries(self):
        for text,k in [
            ("我想听听你们各自最看好的方向，有谁忽略了别人的观点？","discussion"),
            ("现在确定只有4周，每周6小时。如果没时间就缩小范围。","time"),
            ("如果只有两周，每周5小时呢？暂时不用修改计划。","question"),
            ("从最开始到现在，哪些决定来自我的偏好？","history"),
            ("如果把数据分析也放进来一起比较，未来两三年呢？","explore"),
            ("能找一些企业真实落地案例吗？","lookup"),
        ]:
            self.assertEqual(classify(text)[0],k,text)

    def test_route_semantics_and_privacy(self):
        box=Room("准备实习")
        box.ask(P,"ownership","私密安排","测试路由输入边界")
        ev=box.submit("哪些企业最近真的在用？")
        model=Router(kind="lookup",owner=I,focus="企业",also=[])
        r=resolve(model,ev,box.goal,[])
        self.assertEqual((r['kind'],r['owner'],r['tokens']),("lookup",I,122))
        self.assertNotIn("私密安排",str(model.data))
        self.assertNotIn("threads",box.view())

    def test_mention_and_non_mutation(self):
        box=Room("目标")
        ev=box.submit("我想了解这是什么",I)
        r=resolve(Router(kind="lookup",owner=J),ev,box.goal,[])
        self.assertEqual(r["owner"],I)
        r=resolve(Router(kind="direction",owner=J),ev,box.goal,[])
        self.assertEqual(r["kind"],"question")
        self.assertEqual(resolve(Router(kind="admin",owner="other"),ev,box.goal,[])["mode"],"fallback")

    def test_exploration_retains_secondary_intents(self):
        ev=Room("后端").submit("如果把数据分析也放进来一起比较，未来两三年如何？")
        r=resolve(Router(kind="explore",owner=J,focus="数据分析",also=["horizon"]),ev,"后端",[])
        self.assertEqual((r["intents"],r["focus"]),(["explore","horizon"],"数据分析"))

    def test_third_person_is_declaration(self):
        t=dict(id="D1",op="revise_profile",kind="ownership",cooperative=True,
               question="用户补充，项目中用户主要负责接口评估，部署由队友完成。")
        self.assertTrue(declaration_only(t))
        reply=SimpleNamespace(artifact={"findings":[]},answer="")
        attach_declaration(reply,t)
        self.assertEqual(reply.artifact["findings"][0]["provenance"],"用户自述")

    def test_specific_preference(self):
        options=[dict(index=i,name=n) for i,n in enumerate(("RAG","智能体","推荐系统"))]
        state=dict(constraints=[dict(id="U1",kind="preference",topic="智能体",text="优先考虑智能体应用，推荐算法作为备选。")])
        self.assertEqual(preference([],state,options),1)

    def test_only_one_missing_skill_probe(self):
        c=SimpleNamespace(tasks={},artifacts=[])
        task=dict(role=P,kind="discussion",event="U1",question="请比较两种方案",depends_on=[])
        for _ in range(2):peer_probe(c,task,"请核查 SQL 的代码依据")
        self.assertEqual(len(c.tasks),1)
        self.assertEqual(task["depends_on"],list(c.tasks))
        c.tasks.clear()
        c.artifacts=[dict(role=P,findings=[dict(quote="SQL",state="supported")])]
        peer_probe(c,task,"请核查 SQL 的代码依据")
        self.assertFalse(c.tasks)

    def test_recovery_respects_hosts(self):
        model=SimpleNamespace(site_settings={J:["example.org"]},
            ask_research=lambda *a:dict(products=[],queries=[dict(item="?",terms=["site:bad.example"]) ]))
        _,plan=make_plan(model,J,"比较智能体和推荐算法实习",{},dict(cooperative=True,intent="compare_roles",id="D1",role=J))
        self.assertTrue(plan)
        self.assertTrue(all(p["hosts"]==["example.org"] and p["fallback"] for p in plan))
        self.assertNotIn('bad.example',str(plan))

    def test_full_calendar_and_evidence(self):
        d=dict(budget=dict(weeks=3,weekly=5,available=15),routes=[dict(name="后端",hours=3,shortfall=0)],
               schedule=[dict(week=1,work=120,parts=[])])
        plan=schedule(d,"后端")
        self.assertEqual(len(plan["weeksPlan"]),3)
        self.assertEqual(plan["total"]+plan["spare"],900)
        self.assertFalse(reading_link("https://example.org/api/resolve-cache/file?download=true"))
        checks=review_points(dict(diagnosis=[dict(name="SQL",why="未知",diagnose="复算",refs=["void"])]),[])
        self.assertEqual(checks[0]["why"],"")
