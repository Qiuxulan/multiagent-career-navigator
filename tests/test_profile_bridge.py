"""Offline, persistent Web flow. Replace only model completions and public research."""
from pathlib import Path
import json
import tempfile
import time
import unittest
from unittest.mock import patch

import server
from jnit.profiles import document, PERSONAL
from tests.test_personal import FixtureModel
from tests.test_learning import design


class BridgeModel(FixtureModel):
    def ask_bounded(self, stage, system, data, short):
        self.inputs.append(data)
        if stage == "dispatch.frontier":
            done={t["intent"] for t in data["completed"]}
            tasks=[]
            for intent,question in (("check_requirements","比较两类岗位要求"),("draft_path","按已知周期形成阶段方案")):
                if intent not in done:tasks.append(dict(intent=intent,question=question,reason="回应测试中的比较和规划目标",basis_refs=["USER_GOAL"],trigger="blocking_gap"))
            return dict(ready=not tasks,tasks=tasks,reason="必要比较与规划已办理",checks=[dict(id="Q1",question="岗位比较与阶段安排",status="open" if tasks else "answered",basis_refs=[a["id"] for a in data["results"] if a["findings"]])])
        if stage == "discussion.summary":
            return dict(findings=[dict(statement="保留已核实的岗位与学习安排",evidence_refs=list(data["facts"])[-3:])],limitations=[])
        if stage == "solo.rewrite":
            return dict(text="模型只重写这一条")
        if stage == "solo.profile":
            return dict(target="测试", verdict="仅展示有依据的分工", refs=["U0"], next="核查",
                projects=[dict(name="预约",context="场景",work="接口",outcome="记录",refs=["U0"])],
                skills=[dict(name=name,level="自述",basis=name+"实际案例",test="演示",refs=["U0"])
                        for name in ["接口测试", "私有技能标识", "SQL"]],
                resume=[dict(text="简历私有内容"+str(i),boundary="待核验",refs=["U0"]) for i in (1,2)],
                interview=[dict(question="问题",demo="举例",refs=["U0"])]*2)
        if stage == "path.design":
            return design()
        if stage.startswith("council."):
            return dict(pick=0,reason="先验证接口",refs=[data["本方依据"][0][0]])
        if stage == "dialog.public":
            return dict(answer="沿用最新分工",refs=["A00F1"],decision="保留原判")
        return {}


def research(model, role, task, history, dispatch, prompt):
    model.inputs.append(history)
    jobs = role == "职业匹配"
    sid = "job1" if jobs else "industry1"
    text = "负责接口测试与开发，熟悉 SQL" if jobs else "预约产品提供接口测试功能"
    return dict(answer=text,artifact=dict(status="done",brief=text,findings=[
        dict(product="J02" if jobs else "I03",state="supported",statement=text,quote=text,evidence_refs=[sid])],
        sources=[dict(id=sid,title="测试岗位" if jobs else "预约产品",url="https://example.org/"+sid,text=text)]))


def offline_app(archive, models):
    def factory():
        m = BridgeModel()
        models.append(m)
        return m
    return server.create_app(factory, archive_dir=archive)


class ProfileBridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.archive = Path(tmp.name)/"rooms"
        session = server.PersonalSession
        sessions = patch.object(server, "PersonalSession",
                                side_effect=lambda **kw: session(cache_dir=Path(tmp.name)/"personal", **kw))
        sessions.start()
        self.addCleanup(sessions.stop)
        self.models = []
        self.client = offline_app(self.archive,self.models).test_client()
        for name, repl in (("jnit.site_search.run_research",research),):
            p = patch(name,repl)
            p.start()
            self.addCleanup(p.stop)

    def submit(self, goal, role=PERSONAL, parent=None, **params):
        response = self.client.post("/api/runs",json=dict(start_analysis=True,pace="auto",goal=goal,role=role,
                                      parent_id=parent and parent["id"],**params))
        self.assertEqual(response.status_code,202,response.get_json())
        path = "/api/runs/"+response.get_json()["id"]
        for _ in range(450):
            j = self.client.get(path).get_json()
            if j["status"] != "running":
                self.assertIn(j["status"], ("completed","single_completed"),
                    (j["status"],j.get("error"), j.get("coordination",{}).get("failures"),
                     [t.get("dispatch",{}).get("intent") for t in j["turns"]]))
                return j
            time.sleep(.02)
        self.fail("timeout")

    def publish(self, run):
        endpoint = "/api/runs/"+run["id"]+"/profile"
        payload = dict(items=[document(run)["skills"][0]["item_id"]])
        saved = self.client.post(endpoint,json=payload)
        self.assertEqual(saved.status_code,200,saved.get_json())
        self.assertEqual(saved.get_json(),self.client.post(endpoint,json=payload).get_json())
        return saved.get_json()

    def start(self):
        return self.submit("本人负责测试，个人私有目标",names="姓名不共享")

    def test_edit_and_continue(self):
        a = self.start()
        self.assertNotIn("artifact",a["turns"][0]["personal"])
        b = self.submit("请重新分析我的接口测试",parent=a)
        self.assertEqual(a["personal"]["session"], b["personal"]["session"])
        self.assertIn("简历私有内容2",str(self.models[-1].inputs))
        rows = document(b)["resume"]
        c = self.submit("修改第二条", parent=b,profile_action="edit",
                        edit=dict(section="resume",item_id=rows[1]["item_id"],text="改写后的第二条"))
        self.assertEqual(document(c)["resume"][0], rows[0])
        self.assertEqual(document(c)["resume"][1]["text"], "改写后的第二条")
        self.assertEqual(document(c)["skills"],document(b)["skills"])
        self.assertFalse(self.models[-1].inputs)
        d = self.submit("只改写简历第二条，其他保持不变",parent=c)
        self.assertEqual(document(d)["resume"][1]["text"], "模型只重写这一条")
        self.assertEqual(document(d)["resume"][0], rows[0])
        self.assertEqual(self.models[-1].inputs[0]["原句"], "改写后的第二条")
        self.assertNotIn("私有技能标识",str(self.models[-1].inputs))

    def test_shared_qualification_survives_report_filter(self):
        a = self.start()
        basis = "本人编写订单去重查询。手工校验表作者待确认"
        edited = self.submit("更正",parent=a,profile_action="edit",
                             edit=dict(section="skills",item_id=document(a)["skills"][0]["item_id"],text=basis))
        first = self.publish(edited)
        group = self.submit("四周每周六小时，不联网",None,profile_action="import",snapshot_id=first["id"])
        edition = group["report"]["edition"]
        row = next(v for v in edition["sources"] if v["id"]==edition["selfReport"])
        self.assertIn(basis,row["text"])
        self.assertEqual(row["kind"],"self")
        self.assertEqual(row["profileItem"],first["items"][0]["item_id"])
        self.assertNotIn("个人分析缺少能直接引用的材料",edition["checks"])

    def test_transport_error_retries_only_the_failed_model_call(self):
        import requests
        from unittest.mock import Mock
        from jnit.model import Model
        model = Model.__new__(Model)
        model.name,model.key,model.url,model.calls = "offline","fake","https://example.org",[]
        response = Mock(ok=True,status_code=200)
        response.json.return_value = dict(choices=[dict(finish_reason="stop",message={"content":'{"text":"修改"}'})])
        with patch("jnit.model.requests.post",side_effect=[requests.ConnectionError(),response]), patch("jnit.model.time.sleep"):
            self.assertEqual(model.ask_bounded("solo.rewrite","",{},{}),{"text":"修改"})
        self.assertEqual([c["attempt"] for c in model.calls],[1,2])
        with patch("jnit.model.requests.post",side_effect=requests.exceptions.SSLError("CERTIFICATE_VERIFY_FAILED")) as post:
            with self.assertRaises(RuntimeError):
                model.ask_bounded("solo.rewrite","",{}, {})
            self.assertEqual(post.call_count,1)

    def test_group_review_sync(self):
        a = self.start()
        first = self.publish(a)
        g = self.submit("比较后端和算法，四周每周六小时，不联网",None,
                        profile_action="import",snapshot_id=first["id"])
        self.assertEqual({s["role"] for s in g["report"]["sections"]},{PERSONAL,"职业匹配","学习规划"})
        self.assertFalse(any(t["role"]==PERSONAL for t in g["turns"]))
        self.assertIn("接口测试实际案例",str(self.models[-1].inputs))
        for marker in (a["id"],"姓名不共享","私有技能标识","简历私有内容","个人私有目标"):
            self.assertNotIn(marker,str(g)+str(self.models[-1].inputs))
        review = self.submit("单独复核",profile_action="review",review_target=g["id"])
        self.assertIsNone(review["parent_id"])
        self.assertFalse(self.models[-1].inputs)
        edited = self.submit("更正", parent=review, profile_action="edit",
                             edit=dict(section="skills",item_id=first["items"][0]["item_id"],text="仅核对响应码"))
        new = self.publish(edited)
        self.assertEqual(new["version"],2)
        self.client = offline_app(self.archive,self.models).test_client()
        path = "/api/runs/"+g["id"]
        preview = self.client.post(path+"/profile-preview",json={"snapshot_id":new["id"]})
        self.assertEqual(len(preview.get_json()["changes"]["changed"]),1)
        self.assertEqual(self.client.get(path).get_json()["profile_snapshot"],first)
        sync = self.submit("更新画像",None,g,profile_action="sync",snapshot_id=new["id"])
        self.assertEqual(sync["parent_id"],g["id"])
        self.assertTrue(sync["profile_applied"])
        self.assertIn("仅核对响应码",str(self.models[-1].inputs))
        self.assertNotIn("接口测试实际案例",str(self.models[-1].inputs))
        self.assertEqual(len(sync["imports"]),2)
        self.assertFalse(any(t["role"]=="行业分析" for t in sync["turns"]))
        self.assertEqual(self.client.post(path+"/profile-preview",json={"snapshot_id":new["id"]}).status_code,409)
        more = self.submit("只解释一下原因",None,sync,mention="个人分析")
        self.assertTrue(more["scoped"])
        self.assertEqual(more["profile_snapshot"],new)
        self.assertIn("仅核对响应码",str(more["report"]))
        combined = self.submit("仅解释本人分工和正式时间预算，不要调整计划。",None,more,mention=PERSONAL)
        answer=combined["turns"][-1]["answer"]
        self.assertIn("仅核对响应码",answer)
        self.assertIn("24 小时",answer)
        self.assertEqual(combined["revision"],sync["revision"])

    def test_partial_peer_lookup_releases_only_its_discussion_reply(self):
        from jnit.cooperation import Collaboration
        c=Collaboration("测试")
        c.tasks={"probe":dict(status="partial",peer_probe=True),
                 "reply":dict(op="exchange",status="pending",depends_on=["probe"]),
                 "other":dict(op="impact",status="pending",depends_on=["probe"])}
        self.assertEqual(c.eligible(),[c.tasks["reply"]])
        c.tasks["probe"]["peer_probe"]=False
        self.assertEqual(c.eligible(),[])
        c.tasks["probe"].update(peer_probe=True,status="running")
        self.assertEqual(c.eligible(),[])

    def test_verbatim_job_qualification_is_not_user_ownership(self):
        from jnit.cooperation import Collaboration
        from jnit.profiles import seed_profile
        snap=self.publish(self.start())
        q="熟练使用 Excel，具备基础 SQL 操作能力，能独立完成销售数据汇总。"
        page=dict(id="job",title="职位要求",url="https://example.org/jobs",text=q)
        public=dict(role="职业匹配",intent="compare_roles",sources=[page],
                    findings=[dict(statement=q,quote=q,state="supported",product="J05",evidence_refs=["job"])])
        c=Collaboration("数据分析")
        rows=seed_profile(c,snap,[public])
        finding=rows[1]["artifact"]["findings"][0]
        self.assertEqual(finding["state"],"supported")
        self.assertFalse(c.graph.nodes[finding["id"]].get("held"))

    def test_restored_name_recovers_its_original_identity(self):
        from jnit.profiles import restore_added_identity, changes
        first=self.publish(self.start())
        doc=dict(skills=[dict(first["items"][0],item_id="other",basis="更正的自述")])
        restore_added_identity(doc,first)
        diff=changes(first,dict(items=doc["skills"]))
        self.assertEqual(len(diff["changed"]),1)
        self.assertFalse(diff["added"] or diff["removed"])

    def test_reject_unselected_and_cross_parent(self):
        a = self.start()
        res = self.client.post("/api/runs/"+a["id"]+"/profile",json={"items":["bad-id"]})
        self.assertEqual(res.status_code,422)
        res = self.client.post("/api/runs",json=dict(goal="换角色",parent_id=a["id"],start_analysis=True))
        self.assertEqual(res.status_code,422)

    def test_selection_changes_require_a_new_draft(self):
        a = self.start()
        first = self.publish(a)
        endpoint = "/api/runs/"+a["id"]+"/profile"
        different = dict(items=[document(a)["skills"][2]["item_id"]])
        self.assertEqual(self.client.post(endpoint,json=different).status_code,422)
        group = self.submit("四周每周六小时，不联网",None,profile_action="import",snapshot_id=first["id"])
        review = self.submit("单独复核",profile_action="review",review_target=group["id"])
        added = self.submit("补充分工",parent=review,profile_action="edit",
                            edit=dict(section="skills",add=True,name="SQL",text="测试联系 example@example.org"))
        payload = dict(items=[document(added)["skills"][1]["item_id"]])
        second = self.client.post("/api/runs/"+added["id"]+"/profile",json=payload).get_json()
        self.assertNotIn("example@example.org",str(second))
        preview = self.client.post("/api/runs/"+group["id"]+"/profile-preview",json={"snapshot_id":second["id"]})
        diff = preview.get_json()["changes"]
        self.assertEqual(diff["removed"],first["items"])
        self.assertEqual(diff["added"],second["items"])
        self.assertEqual(diff["changed"],[])

    def test_partial_sync_does_not_advance_head(self):
        first = self.publish(self.start())
        group = self.submit("四周每周六小时，不联网",None,profile_action="import",snapshot_id=first["id"])
        review = self.submit("单独复核",profile_action="review",review_target=group["id"])
        edited = self.submit("更正",parent=review,profile_action="edit",
                             edit=dict(section="skills",item_id=first["items"][0]["item_id"],text="只做了人工验证"))
        second = self.publish(edited)
        args = dict(start_analysis=True,profile_action="sync",parent_id=group["id"],goal="同步",snapshot_id=second["id"])
        response = self.client.post("/api/runs", json=dict(args,max_turns=1))
        path = "/api/runs/"+response.get_json()["id"]
        for _ in range(300):
            result = self.client.get(path).get_json()
            if result["status"] != "running":
                break
            time.sleep(.02)
        self.assertEqual(result["status"],"turn_limit")
        self.assertFalse(result["profile_applied"])
        self.assertEqual(result["profile_head"],group["id"])
        self.assertEqual(self.client.get("/api/runs/"+group["id"]).get_json()["profile_snapshot"],first)
        with patch("jnit.edition.schedule",return_value={}):
            response = self.client.post("/api/runs", json=args)
            path = "/api/runs/"+response.get_json()["id"]
            for _ in range(300):
                result = self.client.get(path).get_json()
                if result["status"] != "running":
                    break
                time.sleep(.02)
            self.assertEqual(result["status"],"needs_revision")
            self.assertFalse(result["profile_applied"])
            self.assertEqual(result["profile_head"],group["id"])
        retry = self.submit("重试同步",None,group,profile_action="sync",snapshot_id=second["id"])
        self.assertEqual(retry["profile_head"],retry["id"])

    def test_private_review_with_new_material(self):
        first = self.publish(self.start())
        group = self.submit("四周每周六小时，不联网",None,profile_action="import",snapshot_id=first["id"])
        review = self.submit("单独复核",profile_action="review",review_target=group["id"])
        folder = self.archive.parent/"review-only"
        folder.mkdir()
        (folder/"project.md").write_text("本人负责接口测试，独立核验材料编号 ZZ123", "utf-8")
        checked = self.submit("请基于新材料核对接口测试",parent=review,materials=str(folder))
        self.assertEqual(checked["review_target"],group["id"])
        self.assertIn("ZZ123",str(self.models[-1].inputs))
        self.assertIn("接口测试实际案例",str(self.models[-1].inputs))
        self.assertEqual(document(checked)["skills"][0]["item_id"],first["items"][0]["item_id"])
        current = self.client.get("/api/runs/"+group["id"]).get_json()
        self.assertNotIn("ZZ123",str(current))
        self.assertEqual(current["profile_snapshot"],first)

    def test_unmodified_review_does_not_call_model_or_reschedule(self):
        first = self.publish(self.start())
        group = self.submit("四周每周六小时，不联网",None,profile_action="import",snapshot_id=first["id"])
        review = self.submit("单独复核",profile_action="review",review_target=group["id"])
        self.assertEqual(review["resources"],[])
        self.assertFalse(self.models[-1].inputs)
        self.assertNotIn("私有技能标识",str(review))
        snap = self.publish(review)
        url = "/api/runs/"+group["id"]+"/profile-preview"
        self.assertEqual(self.client.post(url,json=dict(snapshot_id=snap["id"])).status_code,409)
        self.assertEqual(self.client.post(url,json=dict(snapshot_id=first["id"])).status_code,409)
        self.assertEqual(self.client.get("/api/runs/"+group["id"]).get_json()["profile_head"],group["id"])

    def test_selected_projects_flow_without_noise_and_sync(self):
        a = self.start()
        added = self.submit("补充项目", parent=a, profile_action="edit",
                            edit=dict(section="projects", add=True, name="未选噪声项目",
                                      context="无关背景", work="不应进入群聊", outcome="无关结果"))
        doc = document(added)
        self.assertEqual(len(doc["projects"]), 2)
        edited = self.submit("编辑项目", parent=added, profile_action="edit",
                             edit=dict(section="projects", item_id=doc["projects"][0]["item_id"],
                                       name="预约服务重构", context="校园预约高并发",
                                       work="本人实现幂等接口与异常回归测试", outcome="20条用例全部通过"))
        edoc = document(edited)
        saved = self.client.post("/api/runs/"+edited["id"]+"/profile",
                                 json=dict(items=[edoc["skills"][0]["item_id"]],
                                           projects=[edoc["projects"][0]["item_id"]]))
        self.assertEqual(saved.status_code, 200, saved.get_json())
        snap = saved.get_json()
        self.assertEqual(len(snap["projects"]), 1)
        self.assertEqual(snap["projects"][0]["name"], "预约服务重构")
        group = self.submit("四周每周六小时，不联网", None, profile_action="import", snapshot_id=snap["id"])
        self.assertIn("预约服务重构", str(group["imports"]))
        self.assertIn("本人实现幂等接口与异常回归测试", str(self.models[-1].inputs))
        self.assertNotIn("未选噪声项目", str(group) + str(self.models[-1].inputs))
        self.assertEqual(group["resources"], [])
        review = self.submit("单独复核", profile_action="review", review_target=group["id"])
        self.assertEqual(len(document(review)["projects"]), 1)
        self.assertEqual(document(review)["projects"][0]["name"], "预约服务重构")
        updated = self.submit("更正项目结果", parent=review, profile_action="edit",
                              edit=dict(section="projects", item_id=document(review)["projects"][0]["item_id"],
                                        name="预约服务重构", context="校园预约高并发",
                                        work="本人仅设计接口异常用例", outcome="待补充自动化运行日志"))
        udoc = document(updated)
        snap2 = self.client.post("/api/runs/"+updated["id"]+"/profile",
                                 json=dict(items=[udoc["skills"][0]["item_id"]],
                                           projects=[udoc["projects"][0]["item_id"]])).get_json()
        preview = self.client.post("/api/runs/"+group["id"]+"/profile-preview",
                                   json=dict(snapshot_id=snap2["id"])).get_json()
        self.assertEqual(len(preview["changes"]["changed_projects"]), 1)
        self.assertTrue(preview["impact"]["replan"])

    def test_allow_deep_read_enables_on_demand_personal_exploration(self):
        folder = self.archive.parent / "deep-materials"
        folder.mkdir()
        (folder / "notes.md").write_text("项目中实现了 Redis 分布式锁与 SQLite 事务回滚，校验码 DEEP9988。", "utf-8")
        solo = self.submit("请分析我的预约项目", materials=str(folder), names="测试作者")
        doc = document(solo)
        snap = self.client.post("/api/runs/"+solo["id"]+"/profile",
                                json=dict(items=[doc["skills"][0]["item_id"]],
                                          projects=[doc["projects"][0]["item_id"]])).get_json()
        group = self.submit("四周每周六小时，不联网", None, profile_action="import",
                            snapshot_id=snap["id"])
        self.assertEqual(len(group["resources"]), 1)
        self.assertTrue(Path(group["resources"][0]["location"]).samefile(folder))
        self.assertIn("按需深读", str(group["imports"]))
        # Turn 0 still uses only the screened snapshot, without running overview or leaking unselected skills.
        self.assertFalse(any(t["role"] == PERSONAL for t in group["turns"]))
        self.assertNotIn("私有技能标识", str(group) + str(self.models[-1].inputs))
