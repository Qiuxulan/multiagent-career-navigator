import unittest
import engine as e
from jnit.blackboard import Blackboard

class Frozen:
    semantic_review=True

    def __init__(self, overclaim=False):
        self.overclaim=overclaim

    def web(self, query):
        return [dict(kind='正文',text='Redis 为优先项，SQL 为必需项。',
                     title='冻结岗位样本',url='https://example.test/jd',time='fixture')]

    def ask(self, prompt, data, limit=1100):
        if '已有候选' in prompt:
            options=data['候选']
            return {'index':next((x['index'] for x in options if x['role']==e.L),0)}
        if '只产生一条短公开搜索词' in prompt:
            return dict(query='SQL')
        if '证据审查器' in prompt:
            return {'reviews':[dict(index=x['index'],status='rejected' if x['判断']=='Redis 是硬门槛' else 'supported',
                                    reason='优先项和必需项含义不同') for x in data['候选']]}
        role=data['角色']
        materials=data['本轮材料']
        if role==e.P:
            return dict(claims=[dict(id='U1',quote='做过数据库课设',fact='用户自述做过数据库课设')])
        key=next(k for k,v in materials.items() if v['url']=='https://example.test/jd')
        fact='Redis 是硬门槛' if role==e.J and self.overclaim else 'SQL 为必需项'
        return dict(claims=[dict(id=key,quote='Redis 为优先项，SQL 为必需项。',fact=fact)],
                    plan_hours=180 if role==e.L else None,
                    steps=[dict(task='后端与数据工程基础及项目阶段',hours=220,acceptance='能交付有运行记录的可复用项目',source=key)]
                    if role==e.L else [])

class RefactorTests(unittest.TestCase):
    def test_period_and_weekly_commitment_are_separate_constraints(self):
        state=e.session()
        board=Blackboard(state)
        _,budget=board.prepare('', '未来 6 个月，先比较后端与数据工程', 'U1', False)
        self.assertIsNone(budget)
        _,budget=board.prepare('', '每周投入改为 8 小时', 'U2', False)
        self.assertEqual(budget,192)
        _,budget=board.prepare('', '规划周期改为 16 周', 'U3', False)
        self.assertEqual(budget,128)
        self.assertEqual(board.planning['weekly_hours'],8)

    def test_budget_creates_review_without_model_handoff(self):
        traces=[]
        for fixed in (False,True):
            state=e.session()
            e.run(state,'我做过数据库课设，比较后端与数据工程。未来 24 周，每周投入 8 小时。',fixed=fixed,api=Frozen())
            traces.append([x['role'] for x in state['records']])
            learning=next(x for x in state['records'] if x['role']==e.L)
            review=next(x for x in state['records'] if x['trigger']==learning['id'])
            self.assertEqual(review['role'],e.J)
            self.assertTrue(learning['trigger_claims'])
            self.assertEqual(learning['budget_conflict'],dict(estimate=220,limit=192))
            self.assertIn('预算待解决',state['messages'][-1]['report'])
        self.assertEqual(traces[0][:2],[e.L,e.J])
        self.assertEqual(traces[1][:4],[e.P,e.J,e.I,e.L])

    def test_budget_revision_retains_profile_and_invalidates_dependents(self):
        state=e.session()
        board=Blackboard(state)
        def seed(rid,role,deps):
            record=dict(id=rid,role=role)
            state['records'].append(record)
            board.commit(record,[dict(id='U1',fact='sample',start=0,end=3,kind='用户自述',depends_on=deps)],[])
        seed('R1',e.P,[])
        seed('R2',e.L,[])
        seed('R3',e.J,['R2C1'])
        board.planning.update(period=24,period_unit='周',weeks=24,weekly_hours=8)
        affected,budget=board.prepare('', '每周投入改为 4 小时', 'U2', False)
        self.assertEqual((affected,budget),({e.L,e.J},96))
        self.assertEqual([r['id'] for r in board.view()],['R1'])
        self.assertEqual(state['claims']['R3C1']['status'],'stale')
        self.assertEqual(state['claims']['R2C1']['status'],'superseded')

    def test_real_quote_with_wrong_conclusion_is_quarantined(self):
        state=e.session()
        e.run(state,'检查后端岗位',e.J,api=Frozen(overclaim=True))
        self.assertEqual(state['claims']['R1B1']['status'],'rejected')
        self.assertFalse(state['records'][0]['active'])
        self.assertNotIn('Redis 是硬门槛',state['records'][0]['answer'])

    def test_confirmed_conflict_removes_old_claim_from_shared_view(self):
        state=e.session()
        board=Blackboard(state)
        old=dict(id='R1',role=e.J)
        new=dict(id='R2',role=e.I)
        state['records'].extend([old,new])
        def supported(source,fact,**extra):
            return dict(id=source,fact=fact,start=0,end=3,kind='来源支持的判断',**extra)
        board.commit(old,[supported('E1','该公告仍开放')],[])
        impacted=board.commit(new,[supported('E2','同一公告明确写明已关闭',
                                             confirmed_conflicts=['R1C1'])],[])
        self.assertEqual(impacted,{e.J})
        self.assertEqual(state['claims']['R1C1']['status'],'disputed')
        self.assertEqual(state['changes'][-1]['cause'],'R2')
        self.assertEqual([r['id'] for r in board.view()],['R2'])

    def test_learning_repairs_step_with_unadmitted_reference(self):
        class Repair(Frozen):
            def ask(self,prompt,data,limit=1100):
                if prompt.startswith('用已采纳依据'):
                    return {'steps':[dict(task='数据库基础阶段',hours=40,acceptance='通过查询与数据质量验收',
                                          source=data['已采纳依据'][0]['id'])]}
                result=super().ask(prompt,data,limit)
                if 'steps' in result:
                    result['steps'][0]['source']='unknown'
                return result

        state=e.session()
        e.run(state,'未来 24 周，每周投入 8 小时，规划数据工程能力路径',e.L,api=Repair())
        record=state['records'][0]
        self.assertEqual(record['plan_hours'],40)
        self.assertEqual(record['steps'][0]['source'],record['accepted'][0]['id'])
        self.assertIn('数据库基础阶段',record['answer'])
