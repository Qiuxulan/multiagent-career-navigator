"""Offline regressions for request history, evidence, and scoped follow-ups."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from jnit.dialog import Room, classify
from jnit.discourse import budget_safe_text, peer_probe
from jnit.edition import sources, schedule
from jnit.goal_loop import attach_declaration
from jnit.history import ancestors
from jnit.learning import budget, want_review
from jnit.live import declaration_only
from jnit.proof import P,J,I,L
from jnit.site_search import make_plan
from server import create_app


class Continuity(TestCase):
    def test_history_survives_cold_start_and_cache_eviction(self):
        with TemporaryDirectory() as folder:
            parent=None
            for n in range(35):
                key=f"{n+1:032x}"
                job=dict(goal=f"问题 {n}",id=key,parent_id=parent,status="completed",scoped=False,
                         created=f"2026-12-31T03:00:{n:02}", turns=[dict(role=P,turn=1,answer=str(n))],
                         context=[],feedback=[],private="secret",resources=[],calls=[],personal={"token":"hidden"})
                Path(folder,key+".json").write_text(json.dumps(job),"utf8")
                parent=key
            api=create_app(archive_dir=folder).test_client()
            self.assertEqual(len(api.get("/api/runs").get_json()),35)
            for n in range(1,36):
                self.assertEqual(api.get(f"/api/runs/{n:032x}").status_code,200)
            result=api.get(f"/api/runs/{key}/history").get_json()
            self.assertFalse(result["partial"])
            self.assertEqual([j["turns"][0]["answer"] for j in result["segments"]],[str(x) for x in range(34)])
            self.assertNotIn("secret",str(result))
            self.assertNotIn("hidden",str(result))
            self.assertEqual(api.get("/api/runs/bogus/history").status_code,404)

    def test_no_ancestry_cycle(self):
        j=dict(id="a"*32,parent_id="a"*32)
        self.assertEqual(ancestors(j,lambda k:j),([],True))

    def test_project_question_is_not_an_exam(self):
        q="结合我上传的项目看看，哪些工作能写进简历？"
        self.assertFalse(want_review(q))
        self.assertEqual(classify(q,P),("lookup",P))
        self.assertTrue(want_review("刚提交项目，请帮我验收作品"))

    def test_discussion_does_not_reprice_existing_plan(self):
        box=Room("选岗位")
        box.plan={"budget":budget("4周每周6小时")}
        e=box.submit("假如接下来这四周只能选一个，你们各自怎么建议？我想听听你们之间的讨论。")
        self.assertEqual(e["intents"],["discussion"])
        self.assertEqual(classify("大三，本科生"),("eligibility",J))

    def test_ownership_keeps_scope_and_records_self_report(self):
        for text in ["都是我做的，包括工程实现","都是我自己写的采集清洗和事务回滚"]:
            ev=Room("选岗位").submit(text,L)
            self.assertEqual((ev["kind"],ev["owner"]),("ownership",P))
            t=dict(id="D",op="revise_profile",question=text,kind=ev["kind"],cooperative=True)
            self.assertTrue(declaration_only(t))
            response=SimpleNamespace(artifact={"findings":[]},answer="")
            attach_declaration(response,t)
            f=response.artifact["findings"][0]
            self.assertEqual(f["provenance"],"用户自述")
            v=dict(id="F",grade="自述",claim=f["statement"],refs=[])
            rows=sources(dict(sections=[dict(role=P,sources=[],findings=[v])]),[],{"F":{"state":"supported"}})
            self.assertEqual((rows[0]["text"],rows[0]["kind"]),(text,"self"))

    def test_budget_keeps_views_and_drops_only_invalid_sentences(self):
        b=budget("4周每周6小时")
        for msg in ("先做退款口径核对。","SQL 能核对订单数。","建议先展示评分实验。","本周先提交一份对照表。"):
            self.assertEqual(budget_safe_text(msg+"前两周分配20小时。",b),msg)
        valid="四周每周6小时，共24小时。"
        self.assertEqual(budget_safe_text(valid,b),valid)

    def test_spontaneous_probe_has_no_synthetic_user(self):
        c=SimpleNamespace(tasks={},artifacts=[dict(role=J,findings=[dict(state="supported",quote="熟悉SQL")])])
        nxt=dict(role=J,kind="compare",question="如何取舍",topic_key="topic")
        for _ in range(2):peer_probe(c,nxt,"请核实SQL性能优化是否必要")
        self.assertEqual(len(c.tasks),1)
        task=next(iter(c.tasks.values()))
        self.assertNotIn("event",task)
        self.assertEqual(task["intent"],"verify_job_evidence")

    def test_grouped_request_and_industry_sources_stay_in_scope(self):
        for role,code,group,text in [(J,"J02","科技招聘","互联网大厂和国企各输出5个"),(I,"I03","产品公示","分析职业发展前景")]:
            model=SimpleNamespace(site_settings={role:["example.org"]},
                ask_research=lambda *a:dict(products=[code],queries=[dict(item=code,group=group,terms=["数据分析","实习"])]))
            products,plan=make_plan(model,role,text,{"用户目标":"数据分析实习"},{"cooperative":True})
            self.assertTrue(plan and all(row["hosts"]==["example.org"] for row in plan))
            if role==I:self.assertIn("I06",products)
            else:self.assertEqual([q["minimum"] for q in plan[:2]],[5,5])

    def test_search_event_is_credited_only_if_evidence_survives(self):
        from jnit.revisions import audit
        f=dict(id="A2F1",state="assumed",statement="主选",refs=["A1F1"])
        n=dict(id="A1F1",state="supported",triggered_by="U1",source="S",refs=["S"])
        ev=dict(id="U1",kind="lookup",actions=[dict(role=J,turn=1)],status="已采用")
        final=dict(id="A2",intent="finalize_recommendation",findings=[f])
        result=dict(turns=[],feedback=[ev],report=dict(sections=[]),
            coordination=dict(artifacts=[final],evidence=dict(nodes={"A2F1":f,"A1F1":n},issues=[])))
        audit(result)
        self.assertEqual(ev["adopted_by"],["A2F1"])
        n["held"]=True
        audit(result)
        self.assertEqual(ev["adopted_by"],[])

    def test_reduced_plan_retains_real_assignment_and_budget(self):
        d=dict(chosen="数据分析",project="用同一批订单对照退款金额",budget=budget("4周每周6小时"),
               routes=[dict(name="数据分析",hours=34,shortfall=10)])
        p=schedule(d,"数据分析")
        self.assertIn("退款",p["project"])
        self.assertEqual(p["total"]+p["spare"],24*60)
