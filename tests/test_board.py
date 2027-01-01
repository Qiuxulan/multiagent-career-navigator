import unittest

from jnit.agenda import Agenda
from jnit.agents import Reply
from jnit.capabilities import upgrade, table, resume_board, cost_statement
from jnit.personal.privacy import PROFILE_LINE, metric_spacing
from jnit.proof import P
from jnit.publication import project_recommendation


class BoardChecks(unittest.TestCase):
    def setup_case(self):
        a = Agenda("比较实习方向", 0, "quality")
        a.opening(P)
        task = a.choose(None)
        src = dict(
            id="E1",
            kind="local_file",
            text="测试日志给出了混合检索代码。",
            path="项目/lookup.py",
        )
        c = dict(
            id="C1",
            source="E1",
            quote=src["text"],
            status="supported",
            fact="项目有混合检索代码",
        )
        reply = Reply(
            answer="测试",
            artifact=dict(
                status="done",
                findings=[
                    dict(statement=c["fact"], state="supported", evidence_refs=["C1"])
                ],
            ),
            personal=dict(sources=[src], claims=[c]),
        )
        art = a.ingest(task, reply, 1)
        return a, dict(artifact=art, personal=reply.personal)

    def test_conditional(self):
        for t in [
            "若推荐方向先测出SQL与Hive/Spark离线处理可独立完成，则考虑改选。",
            "本人独立负责的模块与可复现实验未核实",
            "自设验收线：本人独立完成编码与调试",
            "不能证明本人独立实现",
            "本人负责系统评估部分”这一自述",
        ]:
            self.assertFalse(upgrade(t), t)
        for t in [
            "本人独立开发了完整系统",
            "用户已经独立完成了模型训练",
            "本人掌握推荐系统",
            "你精通检索",
            "可直接免修模型训练",
        ]:
            self.assertTrue(upgrade(t), t)

    def test_withdraw_and_resume(self):
        a, t = self.setup_case()
        self.assertIn("检索增强", table(a.graph))
        b = Agenda(a.goal, 0, "quality")
        resume_board(b, [t], a.graph.export())
        self.assertEqual(table(a.graph), table(b.graph))
        self.assertIn("E1", b.graph.pages)
        a.graph.retire(a, "A1F1", "NEW")
        self.assertFalse(table(a.graph))

    def test_ownership_before_publication(self):
        a, t = self.setup_case()
        task = a.add(
            dict(
                intent="finalize_recommendation",
                question="能否独立开发",
                basis_refs=["A1F1"],
                reason="核实",
            ),
            "验证",
        )
        bad = Reply(
            answer="测试",
            artifact=dict(
                status="done",
                findings=[
                    dict(
                        statement="用户独立完成了检索系统",
                        state="assumed",
                        evidence_refs=["A1F1"],
                    )
                ],
            ),
        )
        artifact = a.ingest(task, bad, 2)
        self.assertEqual(artifact["ownership_blocks"], ["A2F1"])
        self.assertNotIn("独立完成", project_recommendation(a.graph, artifact))
        self.assertFalse(a.graph.trace("A2F1"))
        self.assertTrue(a.graph.pending())

    def test_metric_vs_email(self):
        self.assertFalse(PROFILE_LINE.search(metric_spacing("NDCG@5由0.710升至0.718")))
        self.assertTrue(PROFILE_LINE.search(metric_spacing("hello@example.org")))
        self.assertTrue(PROFILE_LINE.search(metric_spacing("demo@5.example.org")))
        self.assertTrue(PROFILE_LINE.search(metric_spacing("NDCG@5.123.com")))

    def test_minutes(self):
        t = [dict(id="A2", name="评测")]
        p = dict(
            budget=dict(available=30, weeks=6, weekly=5),
            pick=0,
            shared=[],
            routes=[
                dict(
                    tasks=t,
                    name="推荐",
                    cost=dict(
                        hours=48,
                        shortfall=18,
                        schedule=[
                            dict(week=1, parts=[dict(id="A2", minutes=300)]),
                            dict(week=7, parts=[dict(id="A2", minutes=180)]),
                        ],
                    ),
                )
            ],
        )
        self.assertIn("余3小时延期", cost_statement(p))

    def test_keep_last_qualification(self):
        from unittest.mock import patch
        from jnit.team import review
        from jnit.proof import J

        text = "这些是项目层面结果。" * 26 + "不能据此认定本人独立完成。"
        with patch(
            "jnit.team.workflow_ask",
            return_value=dict(answer="待核", findings=[dict(statement=text, refs=[])]),
        ):
            out = review(
                None,
                {"协作状态": {"artifacts": []}, "用户目标": "对比", "历史": []},
                dict(
                    intent="finalize_recommendation",
                    basis_refs=[],
                    role=J,
                    question="如何选择",
                ),
            )
        self.assertEqual(out.artifact["findings"][0]["statement"], text)
