"""Regressions for a changed choice, shared time constraints and mixed folders."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from jnit.choices import alternatives, resolve_change
from jnit.dialog import Room
from jnit.study_time import budget, split_availability
from jnit.plan_ledger import reconcile_capacity
from jnit.effort_review import review_estimates
from jnit.personal.limits import Limits
from jnit.personal.overview import priority, sample_size


class ChangedChoice(unittest.TestCase):
    def setUp(self):
        self.plan=dict(routes=[dict(name="接口开发"),dict(name="复现实验",original_name="科研训练（小样本）")])
        self.jobs=["应用开发","数据工程"]
        self.route=dict(model_candidate=dict(kind="direction",focus="第二个方向"))

    def pick(self,text):
        return alternatives(text,self.plan,self.jobs,self.route)

    def test_ambiguous(self):
        choice=self.pick("我想先按照第二个方向试试。之前的成果还能用吗？")
        self.assertIn("数据工程",choice["ask"])
        self.assertIn("科研训练",choice["ask"])
        self.assertEqual(self.pick("我选择第二个岗位。"),dict(career="数据工程"))
        self.assertEqual(self.pick("我选择第二条学习路线。"),dict(index=1))

    def test_reply(self):
        q=self.pick("我先按第二个方向试试。")["ask"]
        c=SimpleNamespace(cooperative=True,artifacts=[dict(ranking=dict(order=self.jobs))])
        ev=dict(text="科研训练",kind="ownership",key="follow",reply_to=q)
        self.assertEqual(resolve_change(c,ev,self.plan,self.route),dict(index=1))
        ev.update(text="我指的是数据工程",key="",reply_to="")
        self.assertEqual(resolve_change(c,ev,self.plan,self.route,[dict(clarification=q)]),dict(career="数据工程"))

    def test_boundaries(self):
        for text in ("如果我改选科研训练，能排下吗？","我只想了解第二个方向","我想按第二个星期的进度走",
                     "之前我选科研训练。","我还没决定，先不改。","我选科研训练还是选接口开发？"):
            self.assertFalse(self.pick(text),text)
        self.assertEqual(self.pick("我决定改选科研训练。如果时间不够，能删掉什么？"),dict(index=1))
        self.assertEqual(self.pick("我选数据工程。"),dict(career="数据工程"))


class SharedTime(unittest.TestCase):
    def test_history_is_not_a_plan(self):
        for text in ("这两年我学了不少东西","这里有大二和大三这两年的文件夹","这两年我参加过比赛。"):
            self.assertNotIn("weeks",budget(text)["confirmed"])
        self.assertEqual(budget("接下来两年每周能投入4小时")["weeks"],104)

    def test_bound_unit(self):
        box=Room("我该怎么准备")
        box.items["time"]=dict(question="每周大约能投入多少小时学习？",status="open",role="学习规划",key="time")
        e=box.submit("30个",key="time")
        self.assertEqual((e["text"],e["original_text"],e["kind"]),("每周30小时","30个","time"))
        self.assertNotIn("weekly",budget("30个")["confirmed"])

    def test_split(self):
        text="大概每天可以有4小时，周末有8小时"
        rates=split_availability(text)
        self.assertEqual((rates["total"],rates["daily"]),(28,36))
        self.assertNotIn("weekly",budget(text)["confirmed"])
        self.assertEqual(budget("工作日每天4小时，周末合计8小时")["weekly"],28)
        self.assertEqual(budget("工作日每天4小时，周末每天8小时")["weekly"],36)

    def test_stale_capacity(self):
        b=budget("四周每周六小时")
        for sample in ("现在一周大约36小时。","这104周按工程18、科研12的节奏走。","这会影响我是按104周排满，还是留出弹性。","预算上限为48小时。"):
            self.assertEqual(reconcile_capacity(b,sample+"先写测试。"),"本期按 4 周、每周最多 6 小时安排。先写测试。")
        for sample in ("如果每周30小时，可以拓展。","之前每周8小时，目前每周6小时。","每周2小时做测试。"):
            self.assertEqual(reconcile_capacity(b,sample),sample)

    def test_long_task_review(self):
        t=dict(id="a",name="实验",minutes=[600,3600,300,180])
        plan=dict(shared=[],routes=[dict(project="课程",tasks=[t])],reviews=[],version=1,budget=budget("20周每周8小时"))
        model=SimpleNamespace(delivery_enabled=True)
        with patch("jnit.context_budget.workflow_ask",return_value=dict(estimates=[])):
            review_estimates(model,plan,"")
            self.assertEqual(plan["estimate_pending"],["实验"])
            self.assertEqual(plan["routes"][0]["tasks"][0]["minutes"],t["minutes"])
        row=dict(id="a",minutes=[60,180,60,60],basis="完成三组各一小时的对照实验和测试")
        with patch("jnit.context_budget.workflow_ask",return_value=dict(estimates=[row])) as ask:
            review_estimates(model,plan,"")
            self.assertEqual(plan["routes"][0]["cost"]["net_minutes"],360)
            review_estimates(model,plan,"")
            ask.assert_called_once()
        self.assertNotIn("estimate_pending",plan)

    def test_breadth(self):
        files=[dict(path=f"课程{i}/实验报告.md") for i in range(40)]
        self.assertLess(priority(files[0]),priority(dict(path="课程0/实验报告模板.md")))
        self.assertEqual(sample_size(Limits(),files),24)
        self.assertEqual(sample_size(Limits(evidence_chars=3600),files),10)
        self.assertEqual(sample_size(Limits(source_limit=8),[dict(path=f"{i}.py")for i in range(90)]),8)
