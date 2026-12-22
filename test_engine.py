import unittest
import engine as e

class Test(unittest.TestCase):
    def test_learning_can_interrupt_and_return(self):
        class Choice:
            def __init__(self,role): self.role=role
            def ask(self,prompt,data,limit):
                i=next(x['index'] for x in data['候选'] if x['role']==self.role)
                return dict(index=i,question='复核预算是否覆盖必需任务',reason='新岗位门槛影响时间')
        agenda=e.Agenda(e.ROLES,False)
        self.assertEqual(agenda.pop()[1],e.P)
        agenda.select(Choice(e.L),['未来 24 周，每周投入 8 小时'],[])
        self.assertEqual(agenda.pop()[1],e.L)
        agenda.select(Choice(e.J),['未来 24 周，每周投入 8 小时'],[])
        self.assertEqual(agenda.pop()[1],e.J)
        self.assertTrue(agenda.add(e.L,'按重新核实的门槛调整练习','R3 · 新岗位样本',0))
        agenda.select(Choice(e.L),['未来 24 周，每周投入 8 小时'],[])
        self.assertEqual(agenda.pop()[1],e.L)

    def test_user_only(self):
        self.assertTrue(e.needs_user('请确认：你能否独立写出缓存逻辑？'))
        self.assertTrue(e.needs_user('你的 Redis 缓存项目能否讲清击穿处理？'))
        self.assertTrue(e.needs_user('请个人分析核查课程项目是否实际实现过缓存一致性方案'))
        self.assertFalse(e.needs_user('核对日志中能否定位个人排错记录'))
        self.assertFalse(e.needs_user('请逐条复核你计划投递的岗位 JD 是否有消息队列硬门槛'))

    def test_citations(self):
        src={'E1':dict(kind='正文',text='Redis 为加分项'),'E2':dict(kind='摘要',text='必备要求')}
        ok,bad=e.verify([dict(id=k,quote=q,fact='判断') for k,q in
            [('E1','Redis 为加分项'),('E2','必备要求'),('E1','必备要求'),('E3','不存在')]],src)
        self.assertEqual((len(ok),len(bad)),(1,3))

    def test_active_citation_reuse(self):
        class Reuse:
            def ask(self,prompt,data,limit=1100):
                if '选最先解决问题的角色' in prompt:
                    return {'first':e.P,'keep':False,'reason':'先建档'}
                if '只产生一条短公开搜索词' in prompt:
                    return {'query':'上海 后端 实习 Redis'}
                if '你是个人分析。' in prompt:
                    return {'claims':[{'id':'U1','quote':'做过 Redis 课程项目','fact':'用户自述做过 Redis 课程项目'}],
                            'answer':'做过 Redis 课程项目[U1]','next':''}
                if '你是职业匹配。' in prompt:
                    return {'claims':[{'id':'U1','quote':'做过 Redis 课程项目','fact':'用户自述做过 Redis 课程项目'},
                                      {'id':'R2E1','quote':'熟悉 Redis 优先','fact':'该岗位将 Redis 列为优先项'}],
                            'answer':'可结合课程项目投递[U1][R2E1]','next':''}
                if '你是行业分析。' in prompt:
                    return {'claims':[{'id':'R3E1','quote':'熟悉 Redis 优先','fact':'本轮样本将 Redis 列为优先项'}],
                            'answer':'引用本轮网页[R3E1]','next':''}
                if '用新判断对照目标和其他产物' in prompt:
                    return {'next':'','question':'','reason':'','conflict':False}
                raise AssertionError(prompt[:100])
            def web(self,query):
                return [dict(url='https://example.com/job',title='岗位原文',kind='正文',text='熟悉 Redis 优先',time='test')]

        state=e.session()
        e.run(state,'做过 Redis 课程项目，找上海后端实习',fixed=True,
              api=Reuse(),stop=lambda:any(a['role']==e.I and a['active'] for a in state['records']))
        career=state['records'][1]
        self.assertEqual([x['id'] for x in career['accepted']],['U1','R2E1'],career)
        self.assertIn('U1',career['sources'])
        self.assertFalse(career['blocked'])
        industry=state['records'][2]
        self.assertEqual([x['id'] for x in industry['accepted']],['R3E1'])
        self.assertNotIn('R2E1',industry['sources'])
        self.assertFalse(industry['blocked'])

    def test_scheduler_preserves_user_question(self):
        class UserChoice:
            def ask(self,prompt,data,limit):
                return {'index':0,'question':'请个人分析核查课程项目是否实际实现过缓存一致性方案','reason':'缺少个人材料'}
        agenda=e.Agenda(e.ROLES,False)
        question=agenda.select(UserChoice(),['规划周期改为 16 周'],[])
        self.assertIn('是否实际实现过',question)
        self.assertNotIn('是否实际实现过',agenda.todo[0][2])

    def test_priority_and_baseline(self):
        for fixed in (True,False):
            a=e.Agenda(e.ROLES,fixed)
            self.assertEqual(a.pop()[1],e.P)
            self.assertTrue(a.add(e.L,'是否超时','有分歧',0))
            self.assertFalse(a.add(e.L,'是否超时','有分歧',0))
            self.assertEqual(a.pop()[1],e.J if fixed else e.L)

    def test_online_only(self):
        class NoNetwork:
            def ask(self,*args):
                return {'query':'Redis'}
            def web(self,q):
                raise RuntimeError('offline')
        for r in [e.J,e.I,e.L]:
            s=e.session()
            e.run(s,'查资料',r,api=NoNetwork())
            self.assertEqual(len(s['records']),1)
            self.assertFalse(s['records'][0]['active'])

    def test_local_and_revision(self):
        class Profile:
            def ask(self,*args):
                return {'claims':[dict(id='U1',quote='做过实验',fact='自述')],'answer':'做过实验'}
        s=e.session()
        e.run(s,'做过实验',e.P,api=Profile())
        self.assertTrue(s['records'][0]['active'])
        e.run(s,'更正分工',e.P,api=Profile())
        self.assertEqual(s['records'][0]['superseded_by'],'U2')

    def test_targeted_material_search(self):
        class Profile:
            def ask(self,prompt,data,limit=1100):
                matches=[(k,v) for k,v in data['本轮材料'].items() if v.get('path') and '缓存击穿' in v['text']]
                if matches:
                    key,_=matches[0]
                    quote='本人修改了缓存击穿复测脚本'
                else:
                    key,quote='M1','项目使用 Redis'
                return {'claims':[{'id':key,'quote':quote,'fact':'材料中的能力证据'}],
                        'answer':'核验结果['+key+']','next':''}
        store=e.MaterialStore([
            ('README.md','项目使用 Redis'),
            ('docs/debug.md','实验记录\n本人修改了缓存击穿复测脚本\n复测后命中率上升')])
        state=e.session()
        api=Profile()
        e.run(state,'建立项目画像',e.P,material='README.md\n项目使用 Redis',api=api,material_store=store)
        e.run(state,'请核查是否实现过缓存击穿',e.P,api=api,material_store=store)
        current=state['records'][1]
        self.assertEqual(current['material_matches'],['docs/debug.md · 命中第2行'])
        self.assertEqual(current['accepted'][0]['id'],'M2_1_1')
        self.assertEqual(state['sources']['M2_1_1']['path'],'docs/debug.md')

if __name__=='__main__':
    unittest.main()
