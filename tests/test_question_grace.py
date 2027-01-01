from threading import Thread
from time import monotonic, sleep
from unittest import TestCase
from jnit.dialog import Room


class QuestionGraceTests(TestCase):
    def test_personal_cooperative_question_uses_existing_grace(self):
        box=Room("长期职业方向规划")
        box.question_grace_seconds=.04
        question="你更希望长期做研究还是工程落地？"
        box.observe("个人分析",dict(cooperative=True,clarify=dict(
            question=question,reason="影响主方向与备选方向的排序")),"")
        self.assertEqual(box.items["个人分析-ask"]["question"],question)
        started=monotonic()
        box.wait_for_answers()
        self.assertGreaterEqual(monotonic()-started,.03)
        self.assertEqual(box.items["个人分析-ask"]["status"],"open")
        box.submit("更希望做工程落地","个人分析",key="个人分析-ask")
        self.assertEqual(len(box.take()),1)

    def test_cooperative_profile_does_not_add_ownership_question(self):
        box=Room("长期职业方向规划")
        box.observe("个人分析",dict(cooperative=True,
            findings=[dict(provenance="项目或团队结果")],
            unresolved=["材料未写明个人贡献"]),"")
        self.assertFalse(box.items)

    def room(self,seconds=.04):
        box=Room("方向规划")
        box.question_grace_seconds=seconds
        box.ask("行业分析","sector","你想了解哪个行业？","缩小范围")
        return box

    def test_expiry_keeps_question_open_and_does_not_wait_twice(self):
        box=self.room()
        started=monotonic()
        box.wait_for_answers()
        self.assertGreaterEqual(monotonic()-started,.03)
        self.assertEqual(box.items["sector"]["status"],"open")
        self.assertEqual(box.view()["question_wait_seconds"],0)
        started=monotonic()
        box.wait_for_answers()
        self.assertLess(monotonic()-started,.03)
        box.submit("我想了解零售行业","行业分析",key="sector")
        self.assertEqual(len(box.take()),1)

    def test_reply_wakes_waiter_without_consuming_message(self):
        box=self.room(2)
        worker=Thread(target=box.wait_for_answers)
        worker.start()
        deadline=monotonic()+1
        while box.question_deadline is None and monotonic()<deadline:
            sleep(.005)
        self.assertGreater(box.view()["question_wait_seconds"],0)
        box.submit("零售行业","行业分析",key="sector")
        worker.join(.5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(box.take()),1)

    def test_inherited_questions_do_not_restart_grace(self):
        box=self.room()
        child=Room(box.goal,parent=box)
        child.question_grace_seconds=2
        started=monotonic()
        child.wait_for_answers()
        self.assertLess(monotonic()-started,.03)
