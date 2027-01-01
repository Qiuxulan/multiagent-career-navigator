"""Regression coverage for local evidence, grouped challenges and structured retrieval."""
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from jnit.coordinator import Coordinator
from jnit.personal import PersonalSession
from jnit.personal.grounding import recover, rank_claims, prior_claims, provenance
from jnit.personal.structure import csv_summary, sections
from jnit.personal.limits import Limits
from jnit.personal.evidence import EvidenceLedger
from jnit.personal.index import MaterialIndex


class Recorder:
    def __init__(self, responded, decision='supported'):
        self.responded=responded
        self.decision=decision
        self.reviews=[]
        self.profiles=[]

    def ask_personal(self,stage,system,data):
        if stage=='plan':
            return {'groups':[],'queries':[]}
        if stage=='review':
            self.reviews.extend(data['checks'])
            return {'verdicts':[{'index':c['index'],'verdict':self.decision} for c in data['checks']]}
        self.profiles.append(data)
        return self.responded(data)


def file_id(d):
    return next(k for k,s in d['本轮材料'].items() if s['kind']=='local_file')


class RevisionTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)
        self.cache=self.base/'cache'
        self.root=self.base/'sample'
        self.root.mkdir()
        limits=patch.object(Limits,'load',return_value=Limits())
        limits.start()
        self.addCleanup(limits.stop)

    def session(self):
        return PersonalSession(self.root,cache_dir=self.cache)

    def test_whitespace_and_negatives(self):
        self.assertEqual(recover('准确率为\n 0.718。','准确率为0.718。'),'准确率为\n 0.718。')
        for text,quote in [('准确率为\n 0.718。','准确率为0.719。'),('准确率为\n 0.718。','准确率为0.718！'),
                ('共计为 1 2。','共计为12。'),('结果是 A B。','结果是AB。'),('同一\n原句 同一\n原句','同一原句')]:
            self.assertIsNone(recover(text,quote))

    def test_restoration_precedes_review(self):
        (self.root/'报告.md').write_text('测试结果\n准确率为\n 0.718。',encoding='utf8')
        m=Recorder(lambda d:{'claims':[dict(source=file_id(d),quote='准确率为0.718。',fact='准确率为0.718')]})
        result=self.session().analyze(m,'报告概览',{}).personal
        self.assertEqual(m.reviews[0]['claim']['quote'],'准确率为\n 0.718。')
        self.assertEqual(result['trace']['quotes_restored'],1)
        self.assertEqual((result['claims'][0]['line_start'],result['claims'][0]['line_end']),(2,3))

    def test_late_question_gets_a_slot(self):
        statements=['队友甲负责采样','队友乙负责开发','队友丙负责训练','本人负责数据验收','局部修复不保证道路始终连通']
        src={'a':dict(path='x',text='。'.join(statements),kind='local_file')}
        items=[dict(source='a',quote=s,fact=s) for s in statements]
        actual=rank_claims(items,src,'团队分工哪些工作归本人？局部修复能否保证道路始终连通？',3)
        self.assertIn(items[-1],actual)
        self.assertIn(items[-2],actual)
        self.assertEqual(len(actual),3)

    def test_csv_stats_and_cache(self):
        f=self.root/'排名.csv'
        f.write_text('row,rank_before,rank_after\n1,4,1\n2,miss,3\n3,20,miss\n',encoding='utf8')
        m=Recorder(lambda d:{'claims':[dict(source=file_id(d),quote='row,rank_before,rank_after',fact='全表三条记录')]})
        self.session().analyze(m,'排名.csv 有几条记录',{})
        out=m.reviews[0]['source']['csv_stats']
        self.assertEqual(out['rows'],3)
        self.assertEqual(out['numeric_columns'][1]['rank_1_to_10'],1)
        self.assertEqual(float(out['numeric_columns'][1]['mean']),12)
        idx=MaterialIndex(self.root,self.cache)
        self.assertEqual(idx.refresh()['reused'],1)
        self.assertEqual(idx.catalog[f.name]['csv_stats'],out)
        f.write_text('rank\n1\n',encoding='utf8')
        idx.refresh()
        idx.read([f.name])
        self.assertEqual(idx.catalog[f.name]['csv_stats']['rows'],1)
        self.assertIn('error',csv_summary('id,num\n1,2,3\n'))
        self.assertEqual(csv_summary('id,score\n"two\nlines",2\n')['rows'],1)

    def test_structured_functions_and_tables(self):
        stub={'path':'test.py','start':10,'revision':'rev','text':'x=1\ndef example():\n    return 198\nx=2'}
        f=next(piece for _,piece in sections(stub,{'example'}) if piece['structure']=='function')
        self.assertEqual((f['start'],f['end']),(11,12))
        self.assertEqual(f['text'],'def example():\n    return 198')
        tab=dict(stub,path='report.md',text='说明\n表 4\n模型与配置\nBLEU-4\n方案1\n12.3 ± 0.2\n\n末尾')
        t=next(piece for _,piece in sections(tab,{'bleu'}) if piece['structure']=='table')
        self.assertIn('模型与配置',t['text'])
        self.assertIn('12.3',t['text'])

    def test_gap_reopens_report_and_respects_scope(self):
        (self.root/'文档.md').write_text('相关项目说明\n'+'其他内容\n'*350+'后记中的核验依据\n'+'附录\n'*300,encoding='utf8')
        (self.root/'其他.md').write_text('核验依据不应使用',encoding='utf8')
        def answer(d):
            for key,v in d['本轮材料'].items():
                if '后记中的核验依据' in v['text']:
                    return {'claims':[dict(source=key,fact='后记中的核验依据',quote='后记中的核验依据')]}
            return {'claims':[],'gaps':['后记中的核验依据']}
        m=Recorder(answer)
        out=self.session().analyze(m,'文档.md 相关项目说明',{'调度指令':{'id':'D1','intent':'verify_skill'}}).personal
        self.assertEqual(len(m.profiles),2)
        self.assertTrue(out['trace']['supplemental'])
        self.assertEqual(out['claims'][0]['quote'],'后记中的核验依据')
        self.assertTrue(all('其他' not in v['file'] for d in m.profiles for v in d['本轮材料'].values()))
        self.assertLessEqual(out['trace']['evidence_chars'],4200)

    def test_origins_and_reference_guard(self):
        self.assertEqual(provenance({'category':'profile'},{}),'简历自述')
        self.assertEqual(provenance({'category':'course'},{}),'课程材料')
        self.assertEqual(provenance({'category':'project'},{}),'项目或团队结果')
        self.assertEqual(provenance({},dict(scope='contribution',quote='本人负责配置')),'本人分工')
        ledger=EvidenceLedger()
        r=dict(path='仅供参考/业绩',kind='local_file',text='本人负责配置',reference_only=True)
        accepted,rejected=ledger.accept([dict(scope='contribution',source='a',fact='本人负责配置',quote=r['text'])],{'a':r},'核验')
        self.assertFalse(accepted)
        self.assertEqual(len(rejected),1)

    def test_challenge_revises_only_on_verified_material(self):
        f=self.root/'分工.md'
        f.write_text('本人负责接口设计。',encoding='utf8')
        session=self.session()
        co=Coordinator('接口能力')
        start=co.opening('个人分析')
        first=Recorder(lambda d:{'claims':[dict(source=file_id(d),quote='本人负责接口设计',fact='负责接口设计',dimension='项目')]})
        original=session.analyze(first,'接口分工',{})
        old=original.personal['claims'][0]['id']
        co.ingest(start,original,1)
        task=co.add(dict(intent='verify_skill',question='核查分工.md 的接口设计',reason='岗位要求',basis_refs=['A1F1']),'职业匹配')
        history={'调度指令':task,'协作状态':co.view()}
        pending=co.add(dict(intent='explore_roles',question='岗位筛选',reason='相关性',basis_refs=[old]),'个人分析')
        self.assertEqual(prior_claims([original.personal['claims'][0]],task,history,'复核')[0]['id'],old)
        f.write_text('最新分工明确本人仅负责接口验收。',encoding='utf8')
        def answer(d):
            self.assertIn(old,[c['id'] for c in d['已有判断']])
            return {'claims':[dict(source=file_id(d),quote='本人仅负责接口验收',fact='只负责接口验收',
                      dimension='项目',revises=[old],revision_reason='新分工更正了职责')]}
        failed=session.analyze(Recorder(answer,'unsupported'),task['question'],history)
        self.assertFalse(failed.personal['trace']['revisions'])
        updated=session.analyze(Recorder(answer),task['question'],history)
        revision=updated.personal['trace']['revisions'][0]
        self.assertEqual(revision['old'],old)
        self.assertEqual(revision['dispatch_id'],task['id'])
        co.ingest(task,updated,2)
        self.assertEqual(co.artifacts[0]['findings'][0]['state'],'superseded')
        self.assertEqual(pending['basis_refs'],[revision['new']])
        self.assertNotIn(old,co.refs)
        restored=PersonalSession(state=session.save(),cache_dir=self.cache)
        self.assertEqual(restored.ledger.state['claims'][0]['status'],'superseded')
        self.assertEqual(restored.ledger.state['claims'][-1]['revises'],[old])
