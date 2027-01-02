import unittest
from jnit.job_stage import expand, label, requested
from jnit.market_sources import build_queries
from jnit.job_audit import shortlist
from jnit.action_report import guides, practice, positions, JOB, GUIDE, BUDGET
from jnit.delivery_b import compose
from jnit.learning_catalog import targets


def work():
    tasks=[dict(id="K1",name="字段校验",gate="错误处理",output="拒绝日志",fail="复测",minutes=[15,25,15,5])]
    return dict(queries=[],budget=dict(available=2),pick=0,reviews=[],shared=[],
                skills=[dict(name="大模型",state="补练")],
                routes=[dict(name="数据",project="校验工具",goal="可复现",tasks=tasks,
                    cost=dict(net_minutes=60,buffer_minutes=15,hours=1.25,shortfall=0,
                              schedule=[dict(week=1,parts=[dict(id="K1")])]))],resources=[],resource_sources=[])


def sample(p,rid,platform,task="K1"):
    url="https://"+platform+"/"+rid
    p["resources"].append(dict(id=rid,url=url,title=rid,task_id=task,platform=platform,topic="Python",
                               kind="专项练习" if platform=="github.com" else "课程",use="复测",chapter="错误处理"))
    p["resource_sources"].append(dict(id=rid,url=url,title=rid))


class Writer:
    delivery_enabled=True

    def ask_bounded(self,stage,system,data,small):
        self.data=data
        return dict(pages=[dict(sections=[dict(title=title,body="说明",job="p" if title==JOB else "",
                     refs=["A1F1"])]) for title in data["目录"]],
                     guides=[dict(resource="c",intro="异常处理课程",method="核对类型并运行",url="https://invalid.org/")])


class ActionReport(unittest.TestCase):
    def test_search_modes(self):
        self.assertEqual(requested("我大三，帮我比较就业方向"),("实习","正职"))
        self.assertEqual(requested("只看实习，未来考虑正职"),("实习",))
        self.assertEqual(requested("排除实习，找应届岗位"),("正职",))
        self.assertEqual(requested("有实习经历，找全职"),("正职",))
        self.assertEqual(label("数据分析师（校招）","有实习或项目经验优先"),"正职")
        self.assertEqual(label("暑期实习生","2027届在校生"),"实习")
        self.assertEqual(label("工程师","具备实习经历"),"类型待确认")

    def test_search_limits(self):
        scope=["jobs.example.org"]
        plan=build_queries("J",{},"在读，比较岗位",scope,["数据分析","数据开发"])
        self.assertEqual([(p["goal"],p["stage"]) for p in plan],
                         [(g,s) for g in ("数据分析","数据开发") for s in ("实习","正职")])
        self.assertTrue(all(p["hosts"]==scope for p in plan))
        mixed=expand([dict(terms=["研发","校招"],retry=["研发"],product="J02",hosts=scope)],"实习和正职",6)
        self.assertEqual([p["stage"] for p in mixed],["实习","正职"])
        self.assertNotIn("校招",mixed[0]["terms"])
        self.assertEqual(len(expand(mixed,"只找实习",1)),1)

    def test_diverse_pages(self):
        options=[dict(url="https://example.org/"+str(i),stage=s,host="example.org",goal="分析",text="",fingerprint=str(i))
                 for i,s in enumerate(["实习","实习","正职"])]
        self.assertEqual([x["stage"] for x in shortlist(options,["分析"],2)],["实习","正职"])

    def test_real_tasks_before_profile(self):
        p=work()
        self.assertEqual(targets(p,[], "")[0][0],"Python")
        sample(p,"c","csdiy.wiki")
        sample(p,"g","github.com")
        sample(p,"x","github.com","removed")
        items=guides(p,practice(p))
        self.assertEqual([(r["id"],r["minutes"]) for r in items],[("c",15),("g",25)])
        p["resources"][0]["url"]="javascript:alert(1)"
        self.assertEqual([r["id"] for r in guides(p,practice(p))],["g"])
        p["routes"][0]["cost"]["net_minutes"]=100
        self.assertFalse(practice(p))

    def test_group_and_single_use_registry(self):
        p=work()
        sample(p,"c","csdiy.wiki")
        sample(p,"g","github.com")
        source=dict(id="p",url="https://example.org/job",product="J01",title="实习生",text="Python")
        career=dict(turn=1,role="职业匹配",answer="",artifact=dict(sources=[source],
            findings=[dict(id="A1F1",product="J02",statement="校验",quote="Python",evidence_refs=["p"])]))
        study=dict(turn=2,role="学习规划",answer="",artifact=dict(learning=p,findings=[]))
        a=dict(mode="group",status="completed",goal="职业发展",report=dict(decision_state=dict(published=True)))
        writer=Writer()
        compose(writer,a,[career,study])
        pages={p["title"]:p for p in a["report"]["formal"]["pages"]}
        self.assertEqual(len(pages),8)
        self.assertEqual(pages[JOB]["sections"][0]["position"]["stage"],"实习")
        self.assertEqual(pages[GUIDE]["resources"][0]["url"],"https://csdiy.wiki/c")
        self.assertEqual(pages[GUIDE]["resources"][0]["intro"],"异常处理课程")
        self.assertEqual(pages[BUDGET]["practice"]["net"],60)
        self.assertNotIn("invalid.org",str(pages))
        self.assertFalse(positions([career],{}))
        for t in [career,study]:
            a=dict(mode="single",status="single_completed",goal="准备",report={})
            compose(writer,a,[t])
            self.assertEqual(len(a["report"]["formal"]["pages"]),4)
        self.assertEqual(len(a["report"]["formal"]["pages"][2]["resources"]),2)

    def test_resource_only(self):
        p=work()
        sample(p,"c","csdiy.wiki","")
        a=dict(mode="single",status="single_completed",goal="找课",report={})
        t=dict(turn=1,role="学习规划",answer="",artifact=dict(resources=p["resources"],sources=p["resource_sources"]))
        compose(Writer(),a,[t])
        self.assertEqual(a["report"]["formal"]["pages"][2]["resources"][0]["title"],"c")
