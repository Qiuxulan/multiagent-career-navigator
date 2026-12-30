import unittest
from jnit.agents import Reply
from jnit.cooperation import Collaboration
from jnit.council import decide,aggregate,preference,P,J,I,L,ROLES
from jnit.dialog import Room,time_summary
from jnit.learning import budget
from jnit.live import enqueue
from jnit.revisions import effective
from jnit.proof import role_gaps


def sample():
    options=[]
    arts=[]
    for i,label in enumerate(["推荐系统","智能体"]):
        options.append(dict(name=label,project="案例"+str(i),tasks=[dict(id="T",name="演示")],
            cost=dict(hours=8,shortfall=0,schedule=[dict(week=1,parts=[dict(id="T",minutes=480)])])))
    plan=dict(budget=dict(weeks=2,available=12,weekly=6),shared=[],routes=options,pick=0)
    for i,k in enumerate(ROLES,1):
        rows=[dict(id=f"A{i}F1",state="supported",quote="公开材料包含评测",statement="开展评测",evidence_refs=[])]
        if k==L:
            rows[0]["product"]="L03"
            rows.append(dict(rows[0],id="A4F2"))
        arts.append(dict(id=f"A{i}",intent="draft_path" if k==L else "test",role=k,findings=rows))
    arts[-1]["learning"]=plan
    return dict(协作状态=dict(artifacts=arts,decision_refs=[x["id"] for a in arts for x in a["findings"]]))


class Votes:
    def __init__(self):self.called=[]
    def ask_bounded(self,stage,system,data,smaller):
        self.called.append(stage)
        return dict(pick=1 if stage.endswith(J) else 0,refs=[data["本方依据"][0][0]],reason="建议先做评测")


class CouncilTests(unittest.TestCase):
    def test_compact_hour_and_total(self):
        self.assertEqual(time_summary("4周10小时"),"4周，每周10小时")
        self.assertEqual(budget("4周10小时")["available"],40)
        self.assertNotIn("weekly",budget("4周总共10小时")["confirmed"])
        self.assertEqual(budget("4周，每周6小时")["available"],24)
        self.assertEqual(budget("4周，每周10小时。改为每周6小时")["available"],24)

    def test_new_direction_invalidates_preference(self):
        self.assertFalse(effective([dict(kind="preference",topic="智能体"),dict(kind="direction")]))

    def test_joint_not_career_conclusion(self):
        h=sample()
        model=Votes()
        a=decide(model,h,{})
        self.assertEqual(set(model.called),{"council."+k for k in ROLES})
        self.assertEqual(a.artifact["route_pick"],0)
        self.assertEqual(a.artifact["council"]["votes"],[3,1])
        self.assertEqual(set(a.artifact["findings"][0]["evidence_refs"]),{"A1F1","A2F1","A3F1","A4F1","A4F2"})
        self.assertIn("本次可用12小时",a.artifact["findings"][0]["statement"])

    def test_preference_only_reuses_each_opinion(self):
        h=sample()
        a=decide(Votes(),h,{})
        state=h["协作状态"]
        state["artifacts"].append(dict(a.artifact,intent="finalize_recommendation",role=J))
        state["constraints"]=[dict(id="U1",kind="preference",text="我更想投 Agent 应用岗，推荐系统留作备选。")]
        state["decision_refs"].append("U1")
        m=Votes()
        changed=decide(m,h,{})
        self.assertNotIn("U1",changed.artifact["findings"][0]["evidence_refs"])
        self.assertEqual(changed.artifact["council"]["preference_id"],"U1")
        self.assertEqual(changed.artifact["route_pick"],1)
        self.assertFalse(m.called)
        self.assertTrue(all(o["reused"] for o in changed.artifact["council"]["opinions"]))

    def test_missing_industry_cannot_fake_a_vote(self):
        h=sample()
        h["协作状态"]["decision_refs"].remove("A3F1")
        c=decide(Votes(),h,{}).artifact["council"]
        self.assertNotIn(I,c["contributors"])
        self.assertIsNone(c["opinions"][2]["pick"])

    def test_budget_changes_can_preempt_popular_choice(self):
        data=[dict(index=0,shortfall=1),dict(index=1,shortfall=0)]
        options=[dict(pick=0)]*4
        self.assertEqual(aggregate(data,options,None)[0],1)
        decision=aggregate(data,options,0)
        self.assertEqual(decision[0],0)
        self.assertIn("超出预算",decision[1])

    def test_receipt_no_extra_turn(self):
        c=Collaboration("职业选择")
        b=Room(c.goal)
        b.submit("4周10小时")
        enqueue(c,b,b.take())
        t=c.choose(None)
        a=c.ingest(t,Reply(answer="收到",artifact=dict(status="done",findings=[],brief="已确认")),1)
        self.assertTrue(a["receipt_only"])
        self.assertEqual(c.group_no,0)

    def test_local_review_and_explicit_conflict(self):
        c=Collaboration("选择")
        c.graph.nodes["A1F1"]=dict(role=J,kind="judgment",missing=["SQL"],state="tentative",retained="A1F1Q",refs=[])
        q=c.graph.issue("A1F1","程序","SQL无出处","影响门槛",[])
        c.observe_conflicts()
        self.assertEqual(q["status"],"withheld")
        self.assertEqual(q["result"],"A1F1Q")
        self.assertFalse(c.tasks)

    def test_partial_dependencies_require_live_evidence(self):
        c=Collaboration("选择")
        c.tasks={"a":dict(id="a",status="partial"),"b":dict(id="b",event="ev",status="pending",depends_on=["a"])}
        c.artifacts=[dict(task_id="a",status="partial",findings=[dict(id="f")])]
        self.assertFalse(c.eligible())
        c.graph.nodes['f']=dict(kind='judgment',state='supported',quote='实际依据',source='doc')
        self.assertEqual([t['id'] for t in c.eligible()],["b"])
        c.graph.nodes['f']['held']=True
        self.assertFalse(c.eligible())

    def test_direction_requires_new_evidence_first(self):
        c=Collaboration("选择")
        b=Room(c.goal)
        b.submit("我想换方向，改做数据分析实习。")
        enqueue(c,b,b.take())
        ready=c.eligible()
        self.assertEqual({t['role']for t in ready},{J,I})
        plan=next(t for t in c.tasks.values() if t["op"]=="redesign")
        self.assertEqual(set(plan["depends_on"]),{t["id"]for t in ready})

    def test_declaration_records_fact_only_without_reading_profile(self):
        from jnit.live import execute,declaration_only
        t=dict(role=P,kind="ownership",op="revise_profile",question="我负责系统评估。请把团队和本人分开。",event="U2",id="D1",cooperative=True)
        h=sample()
        h["用户目标"]="求职"
        r=execute(None,t,h,None).artifact
        self.assertEqual(r["findings"][0]["quote"],"我负责系统评估")
        self.assertEqual(r["findings"][0]["provenance"],"用户自述")
        self.assertIn("U2",r["findings"][0]["evidence_refs"])
        self.assertFalse(declaration_only(dict(t,material_ids=["doc"])))
        self.assertFalse(declaration_only(dict(t,question="我负责评估。请查一下提交记录。")))

    def test_no_other_role_ids(self):
        class Bad(Votes):
            def ask_bounded(self,*args):
                return dict(pick=1,refs=["A1F1"],reason="掌握未核实的项目")
        a=decide(Bad(),sample(),{}).artifact
        for o in a["council"]["opinions"][1:]:
            self.assertNotIn("A1F1",o["refs"])
            self.assertIsNone(o["pick"])

    def test_preference_does_not_hide_disagreement(self):
        class Same(Votes):
            def ask_bounded(self,*args):
                return dict(super().ask_bounded(*args),pick=0)
        h=sample()
        h["协作状态"]["constraints"]=[dict(id="U1",kind="preference",text="我更想投 Agent 应用岗，推荐系统留作备选。")]
        a=decide(Same(),h,{}).artifact
        self.assertEqual(a["route_pick"],1)
        self.assertIn("四位顾问都建议先做推荐系统",a["findings"][0]["statement"])

    def test_only_industry_business_basis_when_present(self):
        from jnit.council import active_rows
        h=sample()
        s=h["协作状态"]
        a=s["artifacts"][2]
        a["sources"]=[dict(id="q",url="https://jobs.example.cn"),dict(id="b",url="https://example.cn/blog")]
        a["findings"][0]["evidence_refs"]=["q"]
        a["findings"].append(dict(a["findings"][0],id="A3F2",evidence_refs=["b"]))
        s["decision_refs"].append("A3F2")
        self.assertEqual([r[0] for r in active_rows(h)[2][I]],["A3F2"])

    def test_overextended_job_statement(self):
        self.assertTrue(role_gaps("熟悉工具调用并分析长链路失败模式","熟悉工具调用及常用RAG框架"))
        self.assertTrue(role_gaps("掌握CF、LR、DNN","熟悉常见算法和PyTorch"))
