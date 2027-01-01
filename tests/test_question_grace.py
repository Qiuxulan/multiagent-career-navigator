from threading import Thread
from time import monotonic, sleep
from unittest import TestCase
from jnit.dialog import Room


class QuestionGraceTests(TestCase):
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
