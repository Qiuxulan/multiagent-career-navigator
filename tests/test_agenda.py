import unittest
from types import SimpleNamespace

from jnit.agenda import Agenda
from jnit.agents import Reply
from jnit.personal.privacy import public_candidate
from jnit.proof import I, J, P, L, span
from jnit.live import enqueue
from jnit.dialog import Room


class ProofTest(unittest.TestCase):
    def test_span(self):
        self.assertEqual(
            span("学历 硕士\n及以上。", "学历硕士及以上"), "学历 硕士\n及以上"
        )
        self.assertFalse(span("学历 硕士及以上", "熟练掌握 Java"))

    def test_foreign_document_filter(self):
        self.assertFalse(
            public_candidate({"path": "lab/OUTREACH_EMAIL.md", "text": "x"})
        )
        self.assertFalse(
            public_candidate({"path": "课程/数据.txt", "text": "我叫某同学"})
        )
        self.assertTrue(
            public_candidate({"path": "作业/项目.md", "text": "模型评估与测试"})
        )

    def setup_case(self, policy="evidence"):
        c = Agenda("比较实习", 0, policy)
        c.opening(P)
        c.ingest(
            c.choose(None),
            Reply(
                "ok",
                artifact=dict(
                    status="done",
                    planning_context={},
                    findings=[
                        dict(statement="个人材料不足", evidence_refs=["USER_GOAL"])
                    ],
                ),
            ),
            1,
        )
        j = c.choose(None)
        source = dict(
            id="web",
            url="https://example.org/job",
            title="某企业实习",
            text="硕士及以上学历，计算机相关专业。",
            fingerprint="v1",
        )
        a = c.ingest(
            j,
            Reply(
                "JD",
                artifact=dict(
                    status="done",
                    sources=[source],
                    findings=[
                        dict(
                            statement="该岗位要求硕士及以上且熟练Java",
                            quote=source["text"],
                            state="supported",
                            evidence_refs=["web"],
                        ),
                        dict(
                            statement="该岗位要求硕士及以上",
                            quote=source["text"],
                            state="supported",
                            evidence_refs=["web"],
                        ),
                    ],
                ),
            ),
            2,
        )
        return c, a

    def test_missing_term_blocks_and_prioritizes(self):
        c, a = self.setup_case()
        self.assertEqual(a["findings"][0]["proof_gap"], ["Java"])
        self.assertNotIn(
            "A2F1", [f["id"] for f in c.view()["artifacts"][-1]["findings"]]
        )
        self.assertEqual(c.graph.trace("A2F2"), ["web"])
        self.assertEqual(c.choose(None)["issue"], "Q1")
        self.assertTrue(c.completion_gaps(1))

    def test_fixed_order_does_not_jump_for_conflict(self):
        c, _ = self.setup_case("fixed")
        self.assertEqual(c.choose(None)["role"], I)
        self.assertEqual([s["role"] for s in c.slots], [P, J, I])

    def test_merge_and_reopen(self):
        c, a = self.setup_case()
        q = c.graph.issue("A2F1", I, "同一判断", "影响推荐", ["web"])
        self.assertEqual(q["id"], "Q1")
        self.assertEqual(q["origins"], ["程序", I])
        c.graph.epoch += 1
        self.assertEqual(
            c.graph.issue("A2F1", I, "新约束", "影响推荐", ["web"])["id"], "Q2"
        )

    def test_bad_repair_is_withheld(self):
        c, a = self.setup_case()
        t = c.choose(None)
        model = SimpleNamespace(
            ask=lambda *x: dict(
                decision="保留",
                source="web",
                quote="硕士及以上学历，计算机相关专业。",
                statement="熟练Java",
            )
        )
        r = c.graph.resolve(model, t)
        c.ingest(t, r, 3)
        self.assertEqual(c.graph.issues[0]["status"], "withheld")
        self.assertEqual(c.graph.trace("A2F1"), [])
        self.assertEqual(c.graph.trace("A2F2"), ["web"])

    def test_cross_judgment_propagation(self):
        c, a = self.setup_case()
        x = dict(id="A3F1", statement="推荐", state="assumed", evidence_refs=["A2F2"])
        c.artifacts.append(dict(id="A3", role=L, intent="draft_path", findings=[x]))
        c.graph.nodes["A3F1"] = dict(kind="judgment", refs=["A2F2"], state="assumed")
        self.assertEqual(c.graph.trace("A3F1"), ["web"])
        c.graph.retire(c, "A2F2", "new")
        self.assertEqual(c.graph.trace("A3F1"), [])
        self.assertEqual(x["state"], "superseded")
        self.assertNotEqual(a["findings"][0]["state"], "superseded")

    def test_group_fact(self):
        c, _ = self.setup_case()
        box = Room("方向")
        box.ask(L,"time","周期和时间？","排期")
        self.assertFalse(box.take())
        box.submit("每周5小时，准备6周",L,key="time")
        enqueue(c, box, box.take())
        self.assertIn("准备6周", str(c.export(1)))
        self.assertEqual(c.choose(None)["role"], L)

    def test_untrusted_observation_abstention(self):
        c, _ = self.setup_case()
        c.graph.observe(
            c,
            dict(
                owner=J,
                statement="全部要求硕士",
                sources=[
                    dict(title="JD", text="本科及以上", url="https://example.org/job")
                ],
            ),
        )
        audit = c.graph.inspect(
            SimpleNamespace(ask=lambda *x: {"challenges": []}), L, 3
        )
        self.assertFalse(audit["raised"])
        self.assertTrue(
            any(
                i["target"] == "O1" and i["origins"] == ["程序"]
                for i in c.graph.pending()
            )
        )
        self.assertFalse(c.graph.trace("O1"))

    def test_quote_survives_compound_claim(self):
        c, a = self.setup_case()
        atom = next(f for f in a["findings"] if f["id"].endswith("Q"))
        self.assertIn("硕士", atom["statement"])
        self.assertNotIn("Java", atom["statement"])
        c.graph.retire(c, "A2F1", "new")
        self.assertEqual(c.graph.trace(atom["id"]), ["web"])

    def test_publication_excludes_unproven_and_retired_refs(self):
        from jnit.publication import project_recommendation

        c, a = self.setup_case()
        final = {
            "findings": [
                dict(id="X", statement="采用硕士原句", evidence_refs=["A2F2"]),
                dict(id="Y", statement="无法证明的要求", evidence_refs=["A2F1"]),
            ]
        }
        c.graph.nodes.update(X={}, Y={})
        text = project_recommendation(c.graph, final)
        self.assertIn("采用硕士", text)
        self.assertNotIn("无法证明", text)
        self.assertEqual(final["publication"]["omitted"], ["Y"])

    def test_multi_round_privacy(self):
        self.assertFalse(public_candidate(dict(path="资料/名单.md", text="案例")))
        self.assertFalse(public_candidate(dict(path="资料/讲义.md", text="GPA: 3.8")))

    def test_role_fallback_on_disputed_observation(self):
        c, a = self.setup_case()
        c.graph.observe(
            c,
            dict(
                owner=J,
                statement="所有岗位统一要求",
                sources=[dict(title="JD", text="此岗位本科及以上可投")],
            ),
        )
        rv = c.graph.inspect(
            SimpleNamespace(
                ask=lambda *x: {
                    "challenges": [
                        dict(target="O1", reason="已有相反原句", impact="改变资格")
                    ]
                }
            ),
            I,
            3,
        )
        self.assertEqual(len(rv["raised"]), 1)
        i = c.graph.issues[-1]
        self.assertEqual(i["owner"], J)
        self.assertIn(I, i["origins"])
        self.assertFalse(c.graph.trace("O1"))

    def test_recompute_only_newest_invalidated_plan(self):
        c, a = self.setup_case()
        for k in (3, 4):
            f = dict(
                id=f"A{k}F1",
                state="assumed",
                product="L03",
                statement="估算",
                evidence_refs=["A2F2"],
            )
            c.artifacts.append(
                dict(
                    id=f"A{k}",
                    role=L,
                    intent="draft_path",
                    learning={"routes": [{}]},
                    findings=[f],
                )
            )
            c.graph.nodes[f["id"]] = dict(
                kind="judgment", state="assumed", refs=["A2F2"]
            )
            c.refs.add(f"A{k}")
        c.graph.retire(c, "A3F1", "time")
        c.graph.retire(c, "A2F2", "other")
        c.repair_dependents(dict(id="A2"))
        self.assertEqual(c.graph.nodes["A3F1"]["replaced_by"], "time")
        self.assertEqual(
            [t["rebuild_from"] for t in c.eligible() if t.get("rebuild_from")], ["A4"]
        )

    def test_conditions_are_context_not_standalone_proof(self):
        from jnit.publication import project_recommendation
        c,_=self.setup_case()
        c.graph.nodes.update(U1={"kind":"constraint"},X={},Y={})
        a={"findings":[dict(id="X",statement="结合公开条件保留学历要求",evidence_refs=["U1","A2F2"]),
                       dict(id="Y",statement="用户说法不能证明外部条件",evidence_refs=["U1"])]}
        project_recommendation(c.graph,a)
        self.assertEqual(a["publication"]["omitted"],["Y"])
