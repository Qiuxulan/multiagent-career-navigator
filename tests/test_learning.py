"""Offline plan, evidence, revision and asynchronous inbox regression tests."""
import json
import time
import unittest
from threading import Event
from unittest.mock import patch

from jnit.agents import Reply
from jnit.clarifications import Inbox
from jnit.learning import budget, check_work, compute, learning, normalize, render, reprice
from jnit.learning_resources import duration, find_resources, public_terms, fee_evidence
from jnit.scheduler import run


def design(queries=False):
    def task(name):
        return dict(name=name,hours=[1,2,1,0],output="测试日志",gate="通过10例",fail="补测",refs=["C1"])
    def route(name):
        return dict(name=name,goal="可复现",risk="样本偏少",project="模拟数据",tasks=[task("开发"),task("评估")])
    return dict(summary="先验证",pick=0,estimate="小样本",switch="复测失败才切换",
                skills=[dict(name="代码",state="可跳过",refs=["C1"],why="证据",diagnose="测试",fail="练习")],
                shared=[task("基线")],routes=[route("后端"),route("算法")],
                queries=[dict(group="开发文档",terms=[v,"教程"]) for v in ("Python","Docker")] if queries else [])


class Stub:
    def __init__(self):
        self.calls=[]
        self.site_settings={"学习规划":["example.org"]}

    def ask_bounded(self,stage,prompt,data,smaller):
        if stage in ("path.design","path.queries"):return design(True)
        if stage=="path.resources":
            return {"resources":[dict(id=p["id"],quote="Python 官方 入门教程" if n==0 else "伪造的正文",
                               time_quote="每周2小时，共4周",fee_quote="免费",kind="建议投入",
                               chapter="基础",url="https://other.example.org")
                                for n,p in enumerate(data["检索结果"])]}
        if stage=="path.review":
            return dict(answer="已把工时压缩到一周",reviews=[dict(task="T1",verdict="材料通过",ref="C1",quote="本人运行通过10例")])
        return dict(answer="根据补充重新建议")

    def search_sites(self,q):
        word=q.split()[0]
        return [dict(title=word,url="https://example.org/"+word,content=word+" 官方\n入门教程 每周2小时，共4周 "+"内容"*90),
                dict(title=word,url="https://wrong.org/"+word,content=word*60)]


def plan():
    return normalize(design(),{},budget("2周，每周五小时"))


class LearningTests(unittest.TestCase):
    def test_minutes_and_budget(self):
        self.assertEqual(budget("八周，每周十二小时")["available"],96)
        self.assertEqual(budget("6周，每周8.5小时，预留15%")["reserve"],15)
        self.assertEqual(budget("比较方向")["confirmed"],[])
        p=plan()
        self.assertEqual(p["skills"][0]["state"],"先测")
        cost=p["routes"][0]["cost"]
        self.assertEqual((cost["hours"],cost["weeks"],cost["shortfall"]),(15,3,5))
        self.assertIn("24 小时",render(p))
        self.assertIn("尚不能完成",render(p))
        for cap in (1,2,3,5.5,7.3,31):
            c=compute(p["shared"],budget(f"每周{cap}小时"))
            self.assertTrue(all(0<=w["slack"]<=cap*60-w["work"] for w in c["schedule"]))
            self.assertEqual(sum(t["minutes"] for w in c["schedule"] for t in w["parts"]),240)
            self.assertEqual(sum(w["slack"] for w in c["schedule"]),60)
        self.assertEqual(compute([],p["budget"])["weeks"],0)

    def test_duration_and_verified_urls(self):
        self.assertEqual(public_terms(["NDCG","A/B实验"]),["NDCG","AB实验"])
        self.assertEqual(public_terms(["NDCG","A/B/private"]),[])
        self.assertFalse(fee_evidence("Requires a free Groq API key"))
        self.assertEqual(duration("4 weeks, 3 hours per week"),12)
        self.assertEqual(duration("总长1小时30分钟"),1.5)
        for s in ["3-5小时","每周4小时","15课时","10集"]:
            self.assertIsNone(duration(s))
        rows,sources,trace=find_resources(Stub(),design(True)["queries"],"S")
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["hours"],8)
        self.assertEqual(rows[0]["fee"],"未核实")
        self.assertEqual(rows[0]["url"],"https://example.org/Python")
        self.assertIn("\n",rows[0]["quote"])
        self.assertEqual(trace["verified_sources"],1)
        self.assertTrue(trace["unmatched"])

    def test_evidence_required_and_net_cost_reduced(self):
        for origin in ("简历自述","参考资料","项目或团队结果","本人分工"):
            data={"个人佐证":[dict(id="C1",state="supported",quote="本人运行通过10例",provenance=origin)]}
            p=normalize(design(),data,budget(""))
            check_work(Stub(),p,data,data)
            valid=origin=="本人分工"
            self.assertEqual(p["skills"][0]["state"]=="可跳过",valid)
            self.assertEqual(p["reviews"][0]["verdict"]=="材料通过",valid)
            self.assertEqual(p["routes"][1]["cost"]["hours"],10 if valid else 15)
            self.assertEqual(p["reviews"][1]["verdict"],"待验证")

    def test_quoted_evidence_vs_model_budget_claim(self):
        h={"用户目标":"实习","已有发言":[dict(artifact={"learning":plan()})]}
        r=learning(Stub(),"交付",h,{"intent":"finalize_plan","id":"D3"})
        self.assertNotIn("压缩到一周",r.answer)
        self.assertIn("超预算 5.0h",r.answer)
        self.assertIn("L05",r.answer)
        s=Stub()
        s.site_settings={"学习规划":["other.org"]}
        v=learning(s,"每周改成2小时",{"已有发言":[dict(artifact=r.artifact)]},None)
        self.assertNotIn("https://example.org/",v.answer)
        self.assertEqual(v.artifact["status"],"partial")
        self.assertEqual(v.artifact["learning"]["budget"]["weekly"],2)

    def test_recheck_cannot_pass_using_an_older_upload(self):
        old=dict(id="C1",status="supported",quote="本人运行通过10例",provenance="本人分工")
        h={"已有发言":[dict(artifact={"learning":plan()},personal={"claims":[old]}),
                        dict(personal={"claims":[]})]}
        v=learning(Stub(),"我做完了，帮我验收项目",h,None)
        self.assertEqual(v.artifact["learning"]["reviews"][0]["verdict"],"待验证")
        self.assertEqual(v.artifact["learning"]["routes"][0]["cost"]["hours"],15)

    def test_standalone_modes(self):
        course=learning(Stub(),"帮我找课程",{},None)
        self.assertEqual(course.artifact["products"],["L05"])
        self.assertNotIn("L06",course.answer)
        compare=learning(Stub(),"只比较准备成本",{},None)
        self.assertNotIn("search_trace",compare.artifact)
        self.assertNotIn("L06",compare.answer)

    def test_weekly_report_updates_only_named_task(self):
        older=plan()
        r=learning(Stub(),"周报，A1 实际已用2小时，还需1小时，不联网",{"已有发言":[dict(artifact={"learning":older})]},None)
        p=r.artifact["learning"]
        self.assertEqual(p["routes"][0]["cost"]["net_minutes"],9*60)
        self.assertEqual(p["routes"][1]["cost"]["net_minutes"],12*60)
        self.assertEqual(older["routes"][0]["cost"]["net_minutes"],12*60)
        self.assertIn("实际已用 2h",r.answer)


class InboxTests(unittest.TestCase):
    def test_only_ask_for_relevant_missing_information(self):
        box=Inbox("准备实习，八周，每周十小时")
        box.before("个人分析","",{})
        self.assertFalse(box.view()["questions"])
        box.observe("个人分析",dict(findings=[dict(provenance="简历自述")]),"")
        self.assertEqual(box.view()["questions"][0]["key"],"ownership")
        for goal,role in [("准备实习","个人分析"),("帮我找课程","学习规划")]:
            box=Inbox(goal,solo=role)
            box.before(role,"",{})
            self.assertFalse(box.view()["questions"])

    def test_four_owners_deduplicate_and_skip(self):
        b=Inbox("帮我选岗位")
        for role in ["个人分析","职业匹配","行业分析","学习规划"]:
            for _ in range(2):b.observe(role,dict(clarify=dict(question="补充一下？",reason="需要选择")),"")
        self.assertEqual(len(b.view()["questions"]),4)
        b.respond("行业分析-ask","",False,True)
        self.assertEqual(b.view()["questions"][2]["status"],"skipped")
        with self.assertRaises(ValueError):b.respond("行业分析-ask","继续",True)
        self.assertFalse(b.shared())

    def test_public_time_recalculation(self):
        b=Inbox("实习")
        b.before("个人分析","",{})
        with self.assertRaises(ValueError):b.respond("time","以后再说",True)
        with self.assertRaises(ValueError):b.respond("time","每周4小时",False)
        b.respond("time","每周四小时，9周，额外信息",True)
        b.observe("学习规划",dict(learning=plan()),"")
        view=b.view()
        self.assertNotIn("额外信息",str(view))
        self.assertIn("36 小时",view["shared_updates"][0]["update"])
        self.assertIn("至少 4 周",view["shared_updates"][0]["update"])

    def test_shared_in_next_turn_only(self):
        for share in (True,None):
            inbox=Inbox("准备实习")
            seen=[]
            class Model(Stub):
                def ask(self,*_):return {}
            class Personal:
                def save(self):return {}
            def fake(m,role,task,history,**kw):
                seen.append(history.get("补充条件"))
                if role=="个人分析" and share is not None:
                    inbox.respond("time","每周10小时",share)
                proposals=[dict(intent="verify_premise",trigger="new_finding",reason="核实",question="企业应用",basis_refs=["USER_GOAL"])] if len(seen)==1 else []
                return Reply("完成",artifact=dict(status="done",findings=[dict(statement="依据",state="assumed",evidence_refs=["USER_GOAL"])]),dispatch_proposals=proposals)
            with patch("jnit.scheduler.invoke",side_effect=fake):
                result=run(Model(),"准备实习",personal=Personal(),inbox=inbox,min_handoffs=0,max_turns=2)
            self.assertEqual(len(result["turns"]),2)
            self.assertEqual(seen[0],"")
            self.assertEqual("10小时" in seen[1],bool(share))
            self.assertEqual(result["turns"][1]["shared_count"],int(bool(share)))

    def test_http_group_only_and_closed_channels(self):
        from server import create_app
        ready,done=Event(),Event()
        def fake_run(*args,**kw):
            box=kw["inbox"]
            box.observe("职业匹配",dict(unresolved=["实习时长"]),"实习")
            ready.set()
            done.wait(3)
            return dict(status="completed",turns=[])
        with patch("server.run",side_effect=fake_run),create_app(Stub).test_client() as c:
            data=c.post("/api/runs",json={"start_analysis":True,"goal":"求职"}).get_json()
            path="/api/runs/"+data["id"]
            try:
                self.assertTrue(ready.wait(3))
                self.assertEqual(c.get(path+"/inbox").status_code,404)
                for kind in ("private","auto","share"):
                    self.assertEqual(c.post(path+"/messages",json={"type":kind,"text":"拒收"}).status_code,400)
                resp=c.post(path+"/messages",json=dict(type="public",target="职业匹配",reply_key="constraints",text="九月到岗"))
                self.assertEqual(resp.status_code,202)
                public=c.get(path).get_json()
                self.assertEqual(public["questions"][0]["status"],"shared")
                self.assertIn("九月到岗",str(public["feedback"]))
                self.assertNotIn("拒收",str(public))
            finally:
                done.set()
