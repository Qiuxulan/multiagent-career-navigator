import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from jnit.agenda import Agenda
from jnit.dialog import Room
from jnit.live import execute, enqueue
from jnit.agents import Reply
from jnit.proof import P, J, L, I
from jnit.learning import budget
from jnit.capabilities import upgrade
from jnit.dispatch_rules import dispatch_prompt
from jnit.personal.github_history import history, candidates


class GoalTests(unittest.TestCase):
    def case(self, text):
        room = Room("比较实习方向")
        a = Agenda(room.goal, 0, "quality")
        a.artifacts = [
            dict(
                id="A1",
                role=L,
                findings=[],
                intent="draft_path",
                learning=dict(routes=[{}], budget=budget("4周，每周8小时")),
            )
        ]
        room.submit(text, source="群聊")
        enqueue(a, room, room.take())
        return room, a

    def test_ownership_and_same_time(self):
        room, a = self.case(
            "用户自述召回、精排由本人独立完成，待分工说明。下一步按4周×8小时试算"
        )
        self.assertEqual(
            [t["op"] for t in a.tasks.values()], ["revise_profile", "impact"]
        )
        self.assertTrue(room.receipts[0]["same_budget"])

    def test_ownership_and_new_time(self):
        room, a = self.case("我负责召回，时间改为6周，每周5小时")
        self.assertEqual(
            [t["op"] for t in a.tasks.values()],
            ["revise_profile", "reschedule", "impact"],
        )

    def test_direction(self):
        room, a = self.case("现在改做数据分析，每周8小时")
        self.assertEqual([t["role"] for t in a.tasks.values()], [J, I, L, J])

    def test_registered_alias(self):
        from jnit.personal.github_history import declared_account
        self.assertEqual(declared_account("我的 GitHub 账号是 @student-2。"), "student-2")
        for text in ["队友的GitHub账号是a", "若我的GitHub账号是abc", "我的GitHub账号不是zzz"]:
            self.assertEqual(declared_account(text),"")
        room,a=self.case("我的 GitHub 账号是 @student-2。")
        self.assertEqual([t["op"] for t in a.tasks.values()],["repository","impact"])

    def test_soft_target(self):
        from jnit.goal_loop import turn_target
        _, base = self.case("我负责调参")
        self.assertEqual(turn_target(base), 15)
        _, changed = self.case("现在改做数据分析，每周8小时")
        self.assertEqual(turn_target(changed), 19)

    def test_expanded_decision(self):
        from jnit.team import review
        from unittest.mock import patch
        answer = dict(answer="建议", findings=[dict(statement=str(i)) for i in range(6)]
                      + [dict(statement="若取得证据，则改选搜推")])
        d = dict(intent="revise_candidates", role=J, basis_refs=[], question="比较两方向")
        h = {"用户目标":"比较实习方向","协作状态":{"artifacts":[]},"已有发言":[]}
        with patch("jnit.team.workflow_ask",return_value=answer):
            rows = review(None,h,d).artifact["findings"]
        self.assertEqual(len(rows),7)
        self.assertIn("则改选",rows[-1]["statement"])

    def test_dispatch(self):
        room, a = self.case("用户自述召回、精排由本人独立完成。")
        t = a.choose(None)

        def analyze(m, text, h):
            self.assertIn("revise_profile", dispatch_prompt(h["调度指令"]))
            return Reply(
                answer="核验后仍需记录",
                personal=dict(claims=[], sources=[]),
                artifact=dict(status="partial", findings=[]),
            )

        reply = execute(
            None,
            t,
            {"用户目标": room.goal, "已有发言": [], "调度指令": t},
            SimpleNamespace(analyze=analyze),
        )
        self.assertEqual(reply.artifact["status"], "done")
        self.assertEqual(reply.artifact["findings"][0]["provenance"], "用户自述")

    def test_public_scope_and_repeat(self):
        b = Room("职业发展")
        b.ask(P, "p", "你负责哪个项目？", "归属")
        b.ask(J, "j", "你独立完成了哪些部分？", "归属")
        self.assertEqual(len(b.items), 1)
        self.assertFalse(b.take())
        self.assertNotIn("我负责推荐", str(b.view()))
        b.submit("用户自述本人负责推荐")
        b.ask(P, "x", "你独立完成了哪个部分？", "归属")
        self.assertFalse(any(q["status"] == "open" for q in b.items.values()))

    def test_guard_samples(self):
        for s in [
            "先确认本人独立负责范围，未确认前只作团队项目复现",
            "个人贡献说明自述本人实现了模型",
            "某岗要求精通 Python，并能独立完成原型到线上落地",
            "须附本人代码提交记录或团队分工说明",
            "个人贡献证据不足以支持“本人独立完成召回”",
            "确认本人独立完成则搜推优先",
            "若核实为本人独立完成，则改选",
            "用户自述本人独立完成调参，仍待佐证",
            "归属证据二选一：本人代码提交记录或团队分工说明",
        ]:
            self.assertFalse(upgrade(s), s)
        for s in [
            "用户独立完成了调参",
            "本人开发了系统",
            "若另有报告，则本人独立完成了排序",
            "缺少调试日志，但本人精通 Python",
        ]:
            self.assertTrue(upgrade(s), s)

    def test_git(self):
        paths = [
            "app/recommender.py",
            "a/test_recommender.py",
            "app/secrets.py",
            "app/unrelated.py",
        ]
        self.assertEqual(candidates(paths, "召回调参"), [paths[0]])

        def fetch(route):
            if "?" in route:
                return [
                    {"sha": "a" * 40, "parents": [{}, {}]},
                    {"sha": "b" * 40, "parents": [{}]},
                ]
            self.assertTrue(route.endswith("b" * 40))
            return dict(
                sha="b" * 40,
                commit={
                    "author": {"date": "2026-01-01", "email": "hidden@example.com"}
                },
                author={"login": "Writer"},
                files=[
                    dict(
                        filename=paths[0],
                        status="modified",
                        additions=3,
                        deletions=2,
                        patch="+def rank_score():\n+    return score\n+# hidden@example.com",
                    )
                ],
            )

        with TemporaryDirectory() as d:
            res = history(
                dict(id="M01", metadata=dict(owner="A", repo="B", revision="c" * 40)),
                paths,
                "精排",
                Path(d),
                fetch,
            )
            self.assertEqual(len(res["records"]), 1)
            self.assertEqual(res["records"][0]["account"], "Writer")
            self.assertNotIn("hidden", str(res))
            self.assertIn("排序", res["records"][0]["tags"])
