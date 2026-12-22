import gzip
import json
import tempfile
import unittest
from pathlib import Path

from jnit.planning import validate_path
from jnit.retrieval import retrieve
from jnit.job_history import build,hints
from jnit.materials import MaterialStore
from jnit.profile_web import submitted_urls
from jnit.prompts import J,I,L


class RoleTools(unittest.TestCase):
    def test_path_orders_and_detects_cycles_and_unknown_inputs(self):
        a=dict(id='a',source='E1',task='基础',acceptance='产物',hours=40)
        b=dict(id='b',source='E1',task='项目',acceptance='产物',hours=None,requires=['a'])
        path=validate_path([b,a],{'E1'},30)
        self.assertEqual([step['id'] for step in path['steps']],['a','b'])
        self.assertEqual(path['status'],'over_budget')
        self.assertIsNone(path['total_hours'])
        self.assertEqual(validate_path([{**a,'requires':['b']},b],{'E1'},30)['status'],'invalid_graph')
        self.assertEqual(validate_path([b],{'E1'},30)['status'],'insufficient')

    def test_jd_search_retry_fusion_cache_and_recheck(self):
        class Fake:
            def web(self,query):
                suffix='?utm_source=x' if query=='q' else ''
                rows=[dict(url='https://jobs.example/1'+suffix,kind='正文')]
                return rows if query=='q' else rows+[dict(url='https://jobs.example/2',kind='正文')]
        cache={}
        def run(fresh=False):
            return retrieve(Fake(),J,'q','q2',None,cache,fresh=fresh)
        pages,trace=run()
        self.assertEqual((len(pages),trace['web_calls']),(2,2))
        self.assertEqual(run()[1]['cache_hits'],2)
        self.assertEqual(run(True)[1]['web_calls'],2)
        self.assertEqual(retrieve(Fake(),I,'q','q2',None,cache)[1]['cache_hits'],0)

    def test_learning_local_first_and_historical_import(self):
        def local(q,limit):
            return [dict(url=f'https://example.test/{q}',kind='正文')]
        pages,trace=retrieve(None,L,'one','two',local,{})
        self.assertEqual((len(pages),trace['web_calls']),(2,0))
        with tempfile.TemporaryDirectory() as temp:
            ledger=Path(temp)/'ledger.gz'
            db=Path(temp)/'index.sqlite'
            with gzip.open(ledger,'wt',encoding='utf8') as f:
                f.write(json.dumps({'name':'数据工程师','org':'公司'})+'\n')
            self.assertEqual(build(ledger,'2026-11-10','2026-12-09',
                                   dict(title='name',company='org',city='region'),db)['imported'],1)
            self.assertEqual(hints('数据工程',db)[0]['end'],'2026-12-09')

    def test_material_recheck_limits_reads_and_parses_explicit_urls(self):
        calls=[]
        names=[f'file{i}.md' for i in range(12)]+['redis.md']
        def read(path):
            calls.append(path)
            return 'Redis design'
        store=MaterialStore([],paths=names,loader=read)
        self.assertTrue(store.search('Redis'))
        self.assertEqual((calls[0],len(calls)),('redis.md',8))
        self.assertEqual(submitted_urls('资料：https://a.test；项目主页：https://b.test。'),['https://b.test'])
