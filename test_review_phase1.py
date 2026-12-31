import unittest
from unittest.mock import patch
from benchmarks.peer_v1.samples import cases,docs
from jnit.peer_review import assess,compact,scope,specialist
from jnit.deliverables import publish
from jnit.group_voice import conversation
from jnit.scheduler import discussion_view

class Stub:
    def __init__(self,flag=True):
        self.calls=[]
        self.flag=flag
    def ask_bounded(self,stage,system,data,smaller):
        self.calls.append((stage,data))
        if stage=='peer.inspect':
            if 'verdict' in system:return dict(verdict="CHALLENGE" if self.flag else "SUPPORT",reason="需核实",impact="影响决策")
            return dict(challenges=[dict(target="F",reason="需核实",impact="方向",refs=[])] if self.flag else [])
        if '可补查目录' in data:return dict(action="READ",open=[data['可补查目录'][0]['ref'],"not-shared"])
        return dict(action="REVISE",statement="修订判断。",refs=[data['原文'][-1]['ref']])

class ReviewContract(unittest.TestCase):
    def test_all_packets(self):
        self.assertEqual(len(cases()),26)
        for k,row in cases().items():
            for mode in "ABC":
                # Test both response paths on every packet. Gold labels never enter the model.
                for flag in (False,True):
                    stub=Stub(flag)
                    item=row['item']
                    out=assess(stub,item,docs,mode)
                    self.assertNotEqual(out["reviewer"],item["author"])
                    self.assertNotIn(row['gold']['criterion'],compact(stub.calls))
                    self.assertNotIn("problem",compact(stub.calls))
                    if flag:
                        self.assertEqual(out["action"],"REVISE")
                        self.assertTrue(out["traceable"])
                        self.assertEqual(len(stub.calls),3)
                        self.assertEqual(out['opened'],item["library"][:1])
                        if mode=="C":
                            self.assertNotEqual(out['review_key'],out['updated_key'])
                            self.assertEqual(out["affected"],[item["affects"]])
                    else:
                        self.assertFalse(out["opened"])
                        self.assertEqual(len(stub.calls),1)
                        self.assertEqual(out['final'],item['statement'])

    def test_version_and_role(self):
        item=cases()['T01']['item']
        rev=specialist(item)
        key=scope(item,docs,rev)
        self.assertNotEqual(key,scope(item,docs,"学习规划"))
        self.assertNotEqual(key,scope(item,{**docs,"readme":("文档","修订后","版本二")},rev))

    def test_chat_separate_from_report(self):
        row=dict(role="个人分析",turn=2,answer="全量文字",artifact=dict(status="done",intent="feedback_boundary",
              findings=[dict(id="A2F1",statement="暂停依据",state="assumed",evidence_refs=["U1"])]),
              dispatch=dict(kind="exclude",topic="推荐系统"),private={"answer":"不公开"})
        publish(row)
        self.assertIn("先放一边",row["chat_text"])
        self.assertNotIn("不公开",row["chat_text"])
        self.assertNotIn("chat_text",discussion_view([row])[0])
        self.assertNotIn("chat_text",row["message"])

    def test_rebuttal_not_blank(self):
        t=dict(turn=2,role="职业匹配",answer="修订",artifact=dict(status="done",findings=[]),
           evidence_delta=dict(raised=["Q1"],issues=[dict(id="Q1",origins=["职业匹配"],reason="README 是预期效果，尚缺运行记录 A9F3")]))
        publish(t)
        self.assertIn("实际",t["chat_text"])
        self.assertNotIn("A9F3",t["chat_text"])

    def test_no_fictitious_handoff(self):
        t=dict(role="行业分析",turn=1,artifact=dict(id="A1",status="done",brief="两个场景需要区别看。",
               findings=[dict(id="A1F1",statement="两个场景",state="supported",evidence_refs=["s"])]))
        publish(t)
        self.assertNotIn("职业顾问",t["chat_text"])
        t["next_dispatch"]=dict(origin="A1",role="职业匹配",intent="check_requirements")
        publish(t)
        self.assertIn("职业顾问",t["chat_text"])
