from unittest import TestCase
from threading import Thread
from time import sleep
from jnit.dialog import Room,classify
from jnit.discourse import actor_order,retrospective
from jnit.edition import schedule,plain,url
from jnit.proof import P,J,I,L

class Interaction(TestCase):
    def test_intents(self):
        for line,k in [('你们四个都说一下，想听听不同意见','discussion'),('请帮我翻一下检索重排代码','lookup'),
           ('考虑转去做数据分析，时间不变','explore'),('未来三年的成长空间如何','horizon'),('之前有没有不同意见','history'),
           ('假设只有两周，每周6小时','question')]:
            with self.subTest(line):self.assertEqual(classify(line)[0],k)
        self.assertEqual(set(actor_order('discussion',dict(text='每个顾问都说一下'))),{P,J,I,L})
    def test_gate(self):
        for pace in ('guided','confirm'):
            room=Room('测试')
            room.pace=pace
            t=Thread(target=room.wait_for_decision,args=({'learning':{'routes':[{},{}]}},),daemon=True)
            t.start()
            for _ in range(200):
                if room.gate:break
                sleep(.01)
            self.assertTrue(room.gate_control('ready'))
            d=room.gate['deadline']
            self.assertTrue(room.gate_control('typing'))
            self.assertEqual(round(room.gate['deadline']-d),12)
            self.assertTrue(room.gate_control('publish'))
            t.join(2)
            self.assertFalse(t.is_alive());self.assertIsNone(room.gate)
    def test_honest_history(self):
        a=dict(intent="finalize_recommendation",council=dict(chosen="后端",options=["后端","前端"],opinions=[dict(role=P,pick=0),dict(role=J,pick=0)]),findings=[])
        x=retrospective({"协作状态":{"artifacts":[a],"decision_refs":[]}})
        self.assertIn('没有投出相反意见',x.artifact['brief'])
    def test_budget(self):
        d=dict(budget=dict(weeks=4,weekly=6,available=24,reserve=20),routes=[dict(name="智能体",hours=34,shortfall=10)])
        plan=schedule(d,'智能体')
        self.assertEqual([plan['total'],plan['spare']],[1140,300])
        self.assertTrue(plan['valid'])
        self.assertEqual(len(plan['weeksPlan']),4)
        self.assertEqual(schedule(d,"数据分析"),{})
    def test_export(self):
        self.assertEqual(url("javascript:alert()"),'')
        self.assertEqual(url("https://example.org/a?token=abc"),'')
        self.assertNotIn("A1F2",plain("材料（A1F2）。。"))
    def test_allocation(self):
        from jnit.discourse import work_limit,trial_copy
        b={'weeks':4,'weekly':10,'available':40}
        self.assertTrue(work_limit("两周验证期建议推荐复现12小时、智能体端到端12小时",b))
        self.assertFalse(work_limit("前两周各8小时",b))
        self.assertFalse(work_limit("预计用34小时",b))
        self.assertIn("原来的智能体计划先保留",trial_copy("智能体",24,"数据分析岗"))
