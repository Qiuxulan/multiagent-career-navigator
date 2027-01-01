"""Public message contract and report regression checks. No network or real files."""
from copy import deepcopy
import json
import unittest
from unittest.mock import Mock

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from jnit.advisors import ROLES, instructions
from jnit.context_budget import workflow_ask
from jnit.deliverables import SCHEMAS, assemble, build_message, publish, validator
from jnit.scheduler import discussion_view
from jnit.team import review
from tests.test_learning import plan


def turn(role="职业匹配",n=1,intent="compare_roles"):
    return dict(turn=n,role=role,answer="暂时可以作为候选。",artifact=dict(
        task_id="D"+str(n),intent=intent,status="done",findings=[dict(id=f"A{n}F1",product="J04",
        statement="学历要求本科。",quote="学历要求本科",state="supported",evidence_refs=["S1"])],
        sources=[dict(id="S1",title="某企业",text="学历要求本科以上",url="https://example.org/jobs/1"),
                 dict(id="S2",title="无引文",url="https://example.org/jobs/2")]))


class DeliveryTests(unittest.TestCase):
    def test_schemas_and_payload_role_binding(self):
        for p in SCHEMAS.glob("*.schema.json"):
            Draft202012Validator.check_schema(json.loads(p.read_text(encoding="utf8")))
        m=build_message(turn())
        self.assertEqual(m["data"]["eligibility"],["A1F1"])
        self.assertEqual([s["id"] for s in m["sources"]],["S1"])
        self.assertEqual(m["findings"][0]["grade"],"原文支持")
        for bad in [dict(m,role="个人分析"),dict(m,agent="industry"),dict(m,data={}),
                    dict(m,summary="A"*301),dict(m,secret="不能进公用消息")]:
            with self.assertRaises(ValidationError):validator().validate(bad)

    def test_sources_and_unsupported_scores(self):
        t=turn()
        t["artifact"]["sources"][0]["url"]="javascript:alert(0)"
        t["answer"]="匹配度为94%，3份样本。"
        t["artifact"]["findings"][0]["statement"]="置信度 96%，要求有3年经验"
        m=build_message(t)
        self.assertNotIn("94%",m["summary"])
        self.assertNotIn("96%",str(m))
        self.assertIn("3年",str(m))
        self.assertEqual(m["findings"][0]["grade"],"待核实")
        self.assertFalse(m["sources"])

    def test_role_prompts_and_limits(self):
        for r in ROLES:
            text=instructions(r)
            self.assertIn(r,text)
            self.assertIn("群聊",text)
            self.assertIn("分级",text)
        model=Mock()
        workflow_ask(model,"path.design","格式",{}, {})
        self.assertIn(instructions("学习规划"),model.ask_bounded.call_args.args[1])
        workflow_ask(model,"dispatch.choose","选择",{}, {})
        self.assertEqual(model.ask_bounded.call_args.args[1],"选择")
        model.ask_bounded.return_value={"answer":"详细审查","brief":"边界已核对。"}
        result=review(model,{"用户目标":"岗位","协作状态":{"artifacts":[]}},
                      dict(intent="audit_fit",role="职业匹配",question="核查",basis_refs=[]))
        self.assertIn(instructions("职业匹配"),model.ask_bounded.call_args.args[1])
        self.assertEqual(result.artifact["brief"],"边界已核对。")

    def test_privacy_and_role_buckets(self):
        t=turn("个人分析",1,"profile_overview")
        t["personal"]={"claims":[dict(id="S1",quote="原始机密文本",dimension="项目",provenance="简历自述",status="self_reported")]}
        t["private"]={"text":"私聊机密"}
        t["artifact"]["clarify"]={"question":"待问机密"}
        t["artifact"]["findings"][0]["statement"]="简历中的项目 D:/private/abc.txt。"
        publish(t)
        m=t["message"]
        self.assertEqual(m["findings"][0]["grade"],"自述")
        self.assertEqual(m["data"]["projects"],["A1F1"])
        self.assertNotIn("机密",str(m))
        self.assertNotIn("abc.txt",str(m))
        self.assertNotIn("message",discussion_view([t])[0])

    def test_report_drops_superseded_and_keeps_plan(self):
        old=turn()
        publish(old)
        updated=deepcopy(old["artifact"])
        updated["findings"][0]["state"]="superseded"
        new=turn(n=2)
        new["artifact"]["findings"][0]["statement"]="资格待核实"
        study=turn("学习规划",3,"draft_path")
        study["artifact"]["learning"]=plan()
        audit=turn("学习规划",4,"audit_plan")
        audit["artifact"]["brief"]="应预留更多时间。"
        run=dict(turns=[old,new,study,audit],status="needs_revision",mode="group",
                 coordination={"artifacts":[updated]},private={"text":"私下补充"})
        r=assemble(run)
        self.assertEqual(r["missing"],["个人分析","行业分析"])
        self.assertNotIn("私下补充",str(r))
        self.assertEqual(r["sections"][0]["data"]["eligibility"],["A2F1"])
        self.assertEqual(r["sections"][1]["data"]["routes"][0]["hours"],15)
        self.assertEqual(r["sections"][1]["reviews"][0]["summary"],"应预留更多时间。")
        self.assertEqual(r["incomplete"],[])

    def test_invalid_delivery_cannot_end_an_ongoing_run(self):
        bad=turn("学习规划")
        bad["artifact"]["learning"]={"routes":[{}]}
        publish(bad)
        self.assertTrue(bad["delivery_error"])
        self.assertEqual(bad["message"]["status"],"partial")
        validator().validate(bad["message"])

    def test_combined_report_and_standalone(self):
        single=assemble(dict(mode="single",status="single_completed",turns=[turn()]))
        self.assertFalse(single["missing"])
        self.assertEqual(len(single["sections"]),1)
        g=assemble(dict(mode="group",status="completed",turns=[turn(r,n) for n,r in enumerate(ROLES,1)]))
        self.assertEqual(len(g["sections"]),4)
        self.assertEqual(g["incomplete"],[])
