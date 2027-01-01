"""Regression checks for time inputs shared by planning and chat."""
import unittest

from jnit.dialog import Room, classify
from jnit.learning import budget


class StudyTimeTests(unittest.TestCase):
    def test_equivalent_units(self):
        for text, weeks, hours in [
            ("未来一年，每周可以投入约十五小时", 52, 15),
            ("12个月，15h/周", 52, 15),
            ("未来半年，每天90分钟", 26, 10.5),
            ("六个月，每周学三天，每天两个小时", 26, 6),
            ("两个季度，每星期一个半小时", 26, 1.5),
            ("一年半，工作日每天一小时", 78, 5),
            ("八个星期，每周１小时３０分钟", 8, 1.5),
            ("准备28天，周均8.5h", 4, 8.5),
            ("三到六个月，每周8～12小时", 13, 8),
            ("一年，工作日每天1小时，周末每天2小时", 52, 9),
            ("半年，工作日共5小时，周末3小时", 26, 8),
        ]:
            with self.subTest(text=text):
                b = budget(text)
                self.assertEqual((b["weeks"], b["weekly"], b["available"]), (weeks, hours, weeks*hours))
                room = Room(text)
                room.before("学习规划", "", {})
                room.ask("学习规划", "followup", "每周可以投入多少小时？", "核对时间")
                self.assertNotIn("time", room.items)
                self.assertNotIn("followup", room.items)

    def test_background_and_totals_do_not_become_availability(self):
        for text in ("两年开发经验，连续实习三个月，每周到岗三天", "未来三年的行业趋势",
                     "课程共30小时", "2026年12月31日", "过去半年，每周出勤20小时"):
            with self.subTest(text=text):
                self.assertFalse(budget(text)["confirmed"])

    def test_partial_reply_and_change(self):
        room = Room("想做一份学习计划")
        room.before("个人分析", "", {})
        room.submit("三个月", key="time")
        self.assertEqual(room.items["time"]["status"], "open")
        self.assertNotIn("多久", room.items["time"]["question"])
        room.submit("八小时", key="time")
        self.assertEqual(room.items["time"]["status"], "shared")
        room.submit("每周改成六小时")
        self.assertEqual(budget(room.shared())["available"], 78)
        self.assertEqual(classify("未来一年我每周投入6小时")[0], "time")
        self.assertEqual(classify("假设改成半年呢？")[0], "question")

    def test_weekly_known_only(self):
        room = Room("每周能学8小时")
        room.before("学习规划", "", {})
        self.assertNotIn("每周", room.items["time"]["question"])
        room.submit("半年")
        self.assertEqual(room.items["time"]["status"], "shared")
