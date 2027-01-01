"""Offline regression tests. No provider calls or private resources."""

from threading import Event, Thread
import unittest

from jnit.dialog import Room, classify
from jnit.learning import budget
from jnit.live import enqueue, targets, priority_task
from jnit.coordinator import Coordinator
from jnit.report_versions import project, cut_line
from jnit.scheduler import run


class Offline:
    def __init__(self):
        self.calls = []

    def ask_bounded(self, stage, system, data, short):
        return {
            "answer": "该样本只代表一个岗位",
            "refs": ["A1F1"],
            "decision": "保留原判",
        }

    def save(self):
        return {}


def old():
    return [
        dict(
            role="职业匹配",
            turn=1,
            answer="示例",
            artifact=dict(
                task_id="D1",
                id="A1",
                role="职业匹配",
                intent="compare_roles",
                status="done",
                findings=[
                    dict(
                        id="A1F1",
                        state="assumed",
                        statement="某岗位面向本科",
                        evidence_refs=["USER_GOAL"],
                    )
                ],
            ),
        )
    ]


class InteractionTests(unittest.TestCase):
    def test_group_reply_uses_question_key(self):
        b=Room("准备实习")
        b.ask("学习规划","time","多久？","排期")
        e=b.submit("我有4周，每周6小时","学习规划",key="time")
        self.assertEqual(e["reply_to"],"多久？")
        self.assertEqual(b.view()["questions"][0]["answered_by"],e["id"])
        self.assertEqual(b.take()[0]["kind"],"time")
        self.assertIn("每周6小时",b.shared())
        with self.assertRaises(ValueError):b.submit("再改一次",key="time")

    def test_reply_cannot_hijack_another_role(self):
        b=Room("实习")
        b.ask("职业匹配","constraints","能连续实习几个月？","到岗")
        with self.assertRaises(ValueError):b.submit("1个月","学习规划",key="constraints")
        self.assertFalse(b.take())
        b.submit("九月开始","职业匹配",key="constraints")
        self.assertEqual(b.take()[0]["kind"],"eligibility")

    def test_skip_is_non_blocking(self):
        b=Room("实习")
        b.ask("个人分析","ownership","哪部分是你的工作？","归属")
        b.respond("ownership","",True,True)
        self.assertFalse(b.take())
        self.assertEqual(b.view()["questions"][0]["status"],"skipped")
        self.assertNotIn("threads",b.view())
        self.assertNotIn("private",b.view())

    def test_pause_resume(self):
        r = Room("实习")
        r.pause(True)
        seen = Event()

        def work():
            r.take()
            seen.set()

        t = Thread(target=work, daemon=True)
        t.start()
        self.assertFalse(seen.wait(0.04))
        r.pause(False)
        self.assertTrue(seen.wait(1))
        self.assertFalse(r.take(seal=True))
        with self.assertRaises(ValueError):
            r.submit("用户消息")

    def test_newest_time_and_replacement(self):
        r = Room("12周，每周10小时")
        c = Coordinator("实习")
        for text in ("6周，每周5小时", "8周，每周10小时"):
            r.submit(text)
            enqueue(c, r, r.take())
        self.assertEqual(r.receipts[0]["status"], "已被更新替代")
        self.assertEqual(priority_task(c)["question"], "8周，每周10小时")
        self.assertEqual(budget(r.goal + "\n" + r.shared())["available"], 80)
        self.assertEqual(budget("12周，每周10小时\n6周，每周5小时")["available"], 30)

    def test_scoped_question_no_handoff_minimum(self):
        r = Room("实习")
        r.submit("学历条件呢", "职业匹配", "报告追问")
        j = run(
            Offline(),
            "实习",
            personal=Offline(),
            context=old(),
            max_turns=1,
            inbox=r,
            prior=old(),
        )
        self.assertEqual(j["status"], "completed")
        self.assertEqual(j["turns"][0]["artifact"]["id"], "A2")
        self.assertIn("A1F1", j["turns"][0]["artifact"]["findings"][0]["evidence_refs"])
        self.assertEqual(j["coordination"]["completed_handoffs"], 0)
        self.assertEqual(j["feedback"][0]["status"], "保留原判")

    def test_time_reopening_after_duplicate(self):
        r = Room("实习")
        r.submit("6周，每周5小时")
        r.take()
        new = Room("实习", r.public, parent=r)
        new.submit("6周，每周5小时")
        self.assertEqual(len(new.pending), 1)

    def test_routes(self):
        for text, kind in (
            ("只投国企", "eligibility"),
            ("实习中我只负责评测", "ownership"),
            ("改做产品经理", "direction"),
            ("改成8周每周10小时", "time"),
        ):
            self.assertEqual(classify(text)[0], kind)
        self.assertEqual(
            [r for r, _ in targets("time", "学习规划", True)], ["学习规划", "职业匹配"]
        )
        self.assertEqual(
            targets("question", "行业分析", True), [("行业分析", "respond")]
        )

    def test_invalidation_and_archive(self):
        artifact = old()[0]["artifact"]
        artifact["findings"][0]["statement"] = "预算仅48小时"
        s = dict(
            agent="industry",
            findings=[{"id": "A1F1"}],
            data={"cases": ["A1F1"]},
            limitations=[],
        )
        j = dict(
            mode="group",
            coordination=dict(artifacts=[artifact]),
            report=dict(sections=[s]),
            feedback=[
                dict(
                    id="U",
                    kind="time",
                    text="每周5小时",
                    actions=[{"turn": 2}],
                    source="群聊",
                    status="已采用",
                    retired=[],
                )
            ],
        )
        project(j)
        self.assertEqual(s["findings"], [])
        self.assertEqual(j["report"]["archive"][0]["replaced_by"], "U")
        self.assertEqual(artifact["findings"][0]["state"], "assumed")

    def test_schedule_partial_and_deferred(self):
        parts = [
            [{"id": "T", "minutes": 30}, {"id": "A", "minutes": 10}],
            [{"id": "A", "minutes": 20}, {"id": "B", "minutes": 40}],
        ]
        data = dict(
            budget={"weeks": 1},
            schedule=[dict(week=i + 1, parts=arr) for i, arr in enumerate(parts)],
            tasks=[dict(id=k, name=k) for k in "TAB"],
        )
        groups = cut_line(data)
        self.assertEqual([v[0]["id"] for v in groups.values()], list("TAB"))
        self.assertEqual(groups["progress"][0]["later"], 20)

    def test_order_and_dependency(self):
        c = Coordinator("求职")
        c.opening("个人分析")
        r = Room("求职")
        r.submit("为什么？", "行业分析")
        enqueue(c, r, r.take())
        task = c.choose(Offline())
        self.assertEqual(task["role"], "行业分析")
        self.assertEqual(c.decisions[-1]["method"], "user_feedback")
        self.assertEqual(len(c.eligible()), 1)

    def test_retrospective_question_is_not_a_timetable_change(self):
        prompt = "为什么改为每周10小时后，你仍然建议优先做智能体开发？请直接说明依据，不重新搜索。"
        r = Room("准备实习")
        r.plan = {"budget": budget("8周，每周10小时")}
        e = r.submit(prompt, "职业匹配")
        self.assertEqual(e["kind"], "question")
        self.assertFalse(r.public)
        self.assertEqual(
            targets(e["kind"], e["owner"], True), [("职业匹配", "respond")]
        )
        self.assertEqual(
            classify("现在请改为每周5小时，为什么要改我之后会说明")[0], "time"
        )
