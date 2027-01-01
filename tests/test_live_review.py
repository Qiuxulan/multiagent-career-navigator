"""Exercise the online review adapter with deterministic, local reviewers."""
import unittest
from jnit.publication import admissible
from jnit.group_voice import publish_line
from jnit.agenda import Agenda
from jnit.live_review import after_ingest,J,P,I,L
def setup(intent="check_requirements",lines=None):
    c=Agenda("实习比较",0,"quality")
    g=c.graph
    g.page(dict(id="S1",title="AI应用实习",text="了解LLM基本原理，熟悉Prompt Engineering，有RAG/Graph、Embedding等技术实践经验，熟悉LangChain等主流AI框架优先。"))
    a=dict(id="A1",role=J,intent=intent,findings=[])
    c.artifacts=[a]
    c.refs.update(["A1","S1"])
    for i,s in enumerate(lines or ["不会 LangChain 就没有投递资格。","熟悉 LangChain 等主流 AI 框架可作为加分项。"],1):
        fid=f"A1F{i}"
        f=dict(id=fid,product="J04",statement=s,evidence_refs=["S1"],state="supported")
        a['findings'].append(f)
        g.nodes[fid]=dict(id=fid,kind="judgment",role=J,source="S1",quote=g.pages["S1"]["text"],refs=["S1"],statement=s,product="J04",state="supported")
        c.refs.add(fid)
    return c,a

class Reviewer:
    def __init__(self,verdict="SUPPORT"):
        self.verdict=verdict
        self.calls=[]
    def ask_bounded(self,stage,prompt,data,short):
        self.calls.append(stage)
        if self.verdict=="FAIL":raise RuntimeError("offline")
        return {"reviews":[dict(id=x["编号"],verdict=self.verdict if x["编号"].endswith("F1") else "SUPPORT",
               reason="原文写明优先。",impact="影响投递。",say="A1F1 这里说的是优先。",next="核对岗位原文。")
                for x in data["待审"]]}

class TestLive(unittest.TestCase):
    def test_role_evidence_and_version(self):
        c,a=setup()
        m=Reviewer()
        after_ingest(c,m,{},a,1)
        self.assertEqual(m.calls,["peer.inspect"])
        self.assertEqual({r["reviewer"] for r in a["peer_review"]["decisions"]},{L})
        after_ingest(c,m,{},a,2)
        self.assertTrue(all(r["reused"] for r in a["peer_review"]["decisions"]))
        self.assertEqual(len(m.calls),1)
        c.graph.nodes["S1"]["version"]="second"
        after_ingest(c,m,{},a,3)
        self.assertEqual(len(m.calls),2)
        self.assertFalse(c.graph.pending())
    def test_challenge_and_voice(self):
        c,a=setup()
        after_ingest(c,Reviewer("CHALLENGE"),{},a,1)
        c.add_checks()
        c.add_checks()
        self.assertEqual([(t["intent"],t["role"]) for t in c.tasks.values()],[("verify_claim",J)])
        self.assertFalse(admissible(c.graph,"A1F1"))
        self.assertTrue(admissible(c.graph,"A1F2"))
        self.assertNotIn("投递资格",a["approved_text"])
        self.assertNotIn("A1F1",a["peer_review"]["decisions"][0]["say"])
        turn={"artifact":a,"role":J}
        publish_line(turn)
        self.assertIn("核对",turn["chat_text"])
    def test_multiple_final_reviewers_one_repair(self):
        c,a=setup("finalize_recommendation")
        after_ingest(c,Reviewer("NEED_EVIDENCE"),{},a,1)
        c.add_checks()
        self.assertEqual(len(c.tasks),1)
        t=next(iter(c.tasks.values()))
        self.assertEqual((t["intent"],t["role"]),("revise_candidates",J))
        self.assertEqual(set(c.graph.pending()[0]["origins"]),{P,I,L})
        self.assertEqual(t["peer_repair"],["Q1"])
        self.assertFalse(admissible(c.graph,"A1F1"))
    def test_missing_review_never_implies_support(self):
        c,a=setup("finalize_recommendation")
        after_ingest(c,Reviewer("FAIL"),{},a,1)
        self.assertTrue(a["peer_gap"])
        self.assertFalse(a["peer_review"]["inspected"])
        self.assertFalse(c.graph.pending())
    def test_no_feedback_or_solo_review_loop(self):
        for op in ("respond","confirm","boundary"):
            c,a=setup()
            m=Reviewer()
            after_ingest(c,m,{"op":op},a,1)
            self.assertFalse(m.calls)
    def test_recheck_changed_decision(self):
        c,a=setup("finalize_recommendation")
        after_ingest(c,Reviewer("CHALLENGE"),{},a,1)
        c.add_checks()
        t=next(iter(c.tasks.values()))
        b=dict(id="A2",role=J,intent="revise_candidates",findings=[dict(a["findings"][1],id="A2F1",statement="可投递，框架仅为加分项。")])
        c.artifacts.append(b)
        c.graph.nodes["A2F1"]=dict(c.graph.nodes["A1F2"],id="A2F1",statement=b["findings"][0]["statement"])
        after_ingest(c,Reviewer(),t,b,2)
        self.assertEqual(c.graph.nodes["A1F1"]["replaced_by"],"A2F1")
        self.assertTrue(admissible(c.graph,"A2F1"))
        self.assertFalse(c.graph.pending())
        self.assertEqual(len(b["peer_review"]["decisions"]),3)
