import unittest
from jnit.cooperation import Collaboration, P,J,I,L, restore_pending, time_dependent, summarize
from jnit.dialog import Room, classify
from jnit.decision import packet
from jnit.learning import want_review
from jnit.live import enqueue
from jnit.agents import Reply


class CooperationTests(unittest.TestCase):
    def test_start_from_requested_domain(self):
        c=Collaboration("行业趋势和企业案例对我有什么影响？")
        c.opening(P)
        self.assertEqual(c.choose(None)["role"], I)
        self.assertNotIn("audit_fit",[t["intent"] for t in c.tasks.values()])

    def test_direct_question_precedes_time(self):
        c=Collaboration("帮我做选择")
        b=Room(c.goal)
        b.submit("我可以每周8小时，共4周")
        b.submit("这些行业案例说明什么？",I)
        enqueue(c,b,b.take())
        t=c.choose(None)
        self.assertEqual(t["role"],I)
        self.assertTrue(t["addressed"])
        self.assertTrue(any(t["role"]==L and t.get("event") for t in c.tasks.values()))

    def test_group_time_or_trial(self):
        b=Room("选择")
        b.submit("我只有4周，每周8小时",L)
        self.assertEqual(b.take()[0]["kind"],"time")
        b.submit("如果我每周6小时呢？",L)
        self.assertEqual(b.take()[0]["kind"],"question")
        self.assertNotIn("每周6小时",b.shared())
        self.assertEqual(classify("如果每周4小时，怎么安排？",L)[0],"question")

    def test_resume_running_without_completed_deps(self):
        old=Collaboration("问题")
        old.opening(P)
        t=old.choose(None)
        t["depends_on"]=["already_done"]
        c=Collaboration("继续")
        restore_pending(c,Room("继续"),[t,dict(t,id="bad",status="done")])
        self.assertEqual(len(c.tasks),1)
        self.assertEqual(c.tasks[t["id"]]["depends_on"],[])
        self.assertTrue(c.choose(None)["restored"])

    def test_event_without_receipt_is_never_replayed(self):
        c=Collaboration("继续")
        restore_pending(c,Room("继续"),[dict(id="bad",status="pending",event="old")])
        self.assertFalse(c.tasks)

    def test_request_without_basis_is_rejected(self):
        c=Collaboration("帮我做选择")
        c.artifacts=[dict(id="A1",role=P)]
        c.add(dict(intent="verify_skill",question="能力如何",reason="重复"),"A1")
        self.assertFalse(c.tasks)
        self.assertEqual(c.proposals[-1]["status"],"拒绝")

    def test_same_speaker_one_turn(self):
        c=Collaboration("选择")
        c.opening(P)
        t=c.choose(None)
        def step(t,n):
            a=c.ingest(t,Reply(answer="有一项作品",artifact=dict(status="partial",findings=[],brief="有作品")),n)
            return a["discussion_turn"]
        self.assertEqual(step(t,1),1)
        self.assertEqual(step(dict(t,intent="verify_skill"),2),1)
        self.assertEqual(step(dict(t,role=J,intent="compare_roles"),3),2)

    def test_time_change_scope(self):
        t=dict(role=J,intent="finalize_recommendation")
        self.assertFalse(time_dependent(t,dict(id="A8F1",dimension="choice")))
        self.assertTrue(time_dependent(t,dict(id="A8Fcost")))
        self.assertFalse(time_dependent(dict(role=L,intent="draft_path"),dict(id="A4F5",product="L06")))
        self.assertTrue(time_dependent(dict(role=L,intent="draft_path"),dict(id="A4F3",product="L03")))

    def test_packet_uses_only_live_rows(self):
        a=dict(role=J,intent="compare_roles",findings=[dict(id=k,state="supported",statement=k) for k in ["good","withdrawn"]])
        h={"用户目标":"选择","完整记录":"ignore","协作状态":{"decision_refs":["good"],"artifacts":[a]}}
        out=packet(h,dict(question="对比"))
        self.assertNotIn("ignore",str(out))
        self.assertNotIn("withdrawn",str(out))
        self.assertEqual(out["可引用判断"][J][0][0],"good")

    def test_unpublished_and_withdrawn_excluded(self):
        report=dict(sections=[])
        a=dict(intent="feedback_impact",findings=[dict(id="bad")])
        summarize(dict(report=report,coordination=dict(artifacts=[a],evidence=dict(nodes=dict(bad=dict(state="withdrawn",leaves=["old"]))))))
        self.assertEqual(report["overview"],dict(status="阶段稿",items=[]))

    def test_request_for_acceptance_criteria_is_planning(self):
        self.assertFalse(want_review("请给我资源、作品和验收方法"))
        self.assertTrue(want_review("我已提交代码，请帮我验收作品"))

    def test_only_reprice_when_feasibility_unchanged(self):
        from copy import deepcopy
        from jnit.decision import time_only
        cost=dict(shortfall=0,hours=8,schedule=[dict(week=1,parts=[dict(id="t",minutes=480)])])
        r=dict(name="目标",project="作品",tasks=[dict(id="t",name="复现")],cost=cost)
        p=dict(routes=[r],pick=0,shared=[],budget=dict(available=16,weeks=2))
        a=dict(intent="draft_path",learning=p)
        b=dict(intent="finalize_recommendation",id="A2",route_pick=0,findings=[
            dict(id=k,dimension=k,evidence_refs=["basis"],statement="准备目标") for k in ["choice","gap","industry","switch"]])
        z=dict(intent="feedback_reschedule",learning=deepcopy(p),findings=[dict(id="new",product="L03")])
        z["learning"]["budget"]["available"]=12
        h=dict(协作状态=dict(artifacts=[a,b,z],decision_refs=["choice","gap","industry","switch","basis","new"]))
        self.assertIn("12小时",time_only(h,dict(kind="time")).answer)
        self.assertIsNone(time_only(h,dict(kind="time",intents=["time","ownership"])))
        z["learning"]["routes"][0]["cost"]["shortfall"]=1
        self.assertIsNone(time_only(h,dict(kind="time")))
        z["learning"]["routes"][0]["cost"]["shortfall"]=0
        h["协作状态"]["decision_refs"].remove("basis")
        self.assertIsNone(time_only(h,dict(kind="time")))

    def test_changed_pick_precedes_costing(self):
        c=Collaboration("选择")
        plan=dict(pick=0,routes=[dict(name="推荐"),dict(name="智能体")])
        c.artifacts=[dict(intent="draft_path",learning=plan)]
        c.graph.nodes['f']=dict(kind="judgment",state="supported",source="real",quote="支持")
        c.align(dict(route_pick=1,findings=[dict(id="f")]))
        self.assertEqual(plan["pick"],1)

    def test_public_industry_reply_keeps_relevant_evidence(self):
        from jnit.live import public_answer
        fact="已有企业把智能体用在推荐策略迭代中。"
        raw=fact+"你负责训练模型，可以跳过基础课。"
        self.assertEqual(public_answer(raw,I,["x"],[("x",fact,"supported")]),fact)
        self.assertEqual(public_answer(raw,I,[],[]),raw)

    def test_budget_overclaim_replaced_by_schedule(self):
        from jnit.decision import reconcile_action
        r=dict(name="实习准备",tasks=[dict(id="t",name="复现"),dict(id="s",name="交付")],
               cost=dict(schedule=[dict(week=1,parts=[dict(id="t",minutes=60)]),dict(week=3,parts=[dict(id="s",minutes=60)])]))
        pl=dict(learning=dict(pick=0,routes=[r],shared=[],budget=dict(weeks=2)),findings=[dict(id="A5F1",product="L03")])
        rows=[dict(dimension="action",statement="两周内唯一能做完的方案")]
        reconcile_action(rows,pl,0)
        self.assertEqual(rows[0]["evidence_refs"],["A5F1"])
        self.assertIn("交付留到下一阶段",rows[0]["statement"])
        self.assertNotIn("唯一",rows[0]["statement"])
