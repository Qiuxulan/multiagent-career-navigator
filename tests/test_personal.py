"""Offline regression tests. All materials, caches and model responses are synthetic."""
import json
from pathlib import Path
import time
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from jnit.cancellation import RunStopped
from jnit.model import Model
from jnit.personal import PersonalSession
from jnit.personal.context import select, window
from jnit.personal.index import MaterialIndex
from jnit.personal.limits import Limits


class FixtureModel:
    def __init__(self, supplement=False):
        self.calls = []
        self.inputs = []
        self.supplement = supplement
        self.profiles = 0

    def ask(self, system, data):
        self.inputs.append(data)
        if '文件' in data:
            return {'groups': [], 'queries': []}
        if 'checks' in data:
            return {'verdicts': [dict(index=c['index'], verdict='supported') for c in data['checks']]}
        self.profiles += 1
        if self.supplement and self.profiles > 1:
            raise RuntimeError('synthetic failure')
        for key, source in data['本轮材料'].items():
            if source['kind'] != 'local_file':
                continue
            quote = source['text'][:22]
            return dict(claims=[dict(source=key, quote=quote, fact=quote, basis='material')],
                        extra_queries=['TARGETMARK'] if self.supplement else [])
        return dict(claims=[])


class PersonalTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / '资料'
        self.root.mkdir()
        self.cache = self.root.parent / 'cache'
        limits = patch.object(Limits, 'load', return_value=Limits(overview_files=12,source_limit=8,evidence_chars=9000))
        limits.start()
        self.addCleanup(limits.stop)
        self.cv = self.root / '简历.md'
        self.cv.write_text('简历记录：本人负责开发清洗模块。 CVOLD', encoding='utf8')

    def session(self):
        return PersonalSession(self.root, cache_dir=self.cache)

    def add_code(self):
        for i in range(40):
            content = 'def TARGETMARK(): return 28' if i == 28 else f'# sample {i}\npass'
            (self.root / f'f{i:02}.py').write_text(content, encoding='utf8')

    def test_inventory_cache_mutation_and_removal(self):
        self.add_code()
        (self.root / 'secrets.txt').write_text('do not read', encoding='utf8')
        session = self.session()
        with patch('jnit.personal.index.parse_file') as parse:
            stats = session.prepare()['stats']
            self.assertEqual((stats['discovered'], stats['read_bytes']), (41, 0))
            parse.assert_not_called()
        first = session.analyze(FixtureModel(), '个人概览', {}).personal
        self.assertEqual(first['trace']['index_stats']['parsed'], 12)
        self.assertIn('CVOLD', first['claims'][0]['quote'])
        state = session.save()
        hot = self.session().analyze(FixtureModel(), '个人概览', {}).personal['trace']['index_stats']
        self.assertEqual((hot['parsed'], hot['reused'], hot['read_bytes']), (0, 12, 0))
        self.cv.write_text('全新内容 CVNEW', encoding='utf8')
        changed = PersonalSession(state=state, cache_dir=self.cache)
        changed.prepare()
        self.assertEqual(changed.ledger.state['claims'][0]['status'], 'stale')
        self.assertFalse(changed.index.search('CVOLD'))
        changed.index.expand(['CVNEW'], overview=True)
        self.assertTrue(changed.index.search('CVNEW'))
        self.assertEqual(changed.index.stats['parsed'], 1)
        self.cv.unlink()
        changed.prepare()
        self.assertFalse(changed.index.search('CVNEW'))

    def test_large_inventory_prioritizes_profile_and_can_open_late_reference(self):
        # 12 primary files and 1,988 references, including tempting high-priority names.
        for i in range(11):
            (self.root / f'实验报告{i}.md').write_text(f'本次实验结果编号 {i}', encoding='utf8')
        folder = self.root / '仅供参考'
        folder.mkdir()
        for i in range(1988):
            (folder / f'个人贡献{i:04}.md').write_text(f'Other contributor record {i}', encoding='utf8')
        session = self.session()
        initial = session.analyze(FixtureModel(), '个人概览', {}).personal
        stats = initial['trace']['index_stats']
        self.assertEqual((stats['discovered'], stats['parsed'], stats['reference_files']), (2000, 12, 1988))
        self.assertFalse(any('仅供参考' in p for p in initial['trace']['opened']))
        details = session.analyze(FixtureModel(), '核查 个人贡献1987.md', {}).personal
        sources = [s for s in details['sources'] if s['kind'] == 'local_file']
        self.assertEqual(len(sources), 1)
        self.assertIn('1987', sources[0]['text'])
        self.assertTrue(sources[0]['reference_only'])
        self.assertFalse(sources[0]['allow_assumptions'])
        self.assertEqual(len(details['trace']['opened']), 1)

    def test_named_source_keeps_helper_and_target_in_separate_windows(self):
        source = dict(path='code/demo.js', start=1, id='code',
                      text='function helper() {}\n' + 'let a = 0;\n'*80 +
                           'function target() { helper(); }\n' + 'let b = 0;\n'*80)
        excerpts = select([source], ['demo.js target'], Limits(), False)
        self.assertEqual(len(excerpts), 2)
        self.assertTrue(excerpts[0]['text'].startswith('let a'))
        self.assertIn('function target', excerpts[0]['text'])
        self.assertIn('function helper', excerpts[1]['text'])
        self.assertLessEqual(len(excerpts[1]['text']), excerpts[0]['offset'])
        self.assertEqual(len(select([source], ['target'], Limits(), False)), 1)

    def test_inventory_inherits_project_markers_without_following_ignored_dirs(self):
        root = self.root / 'group' / 'unit'
        (root / 'src').mkdir(parents=True)
        (root / 'node_modules').mkdir()
        (root / 'README.md').write_text('Project heading', encoding='utf8')
        (root / 'src' / 'tool.py').write_text('import math', encoding='utf8')
        (root / 'node_modules' / 'package.js').write_text('ignored', encoding='utf8')
        index = MaterialIndex(self.root, self.cache)
        index.refresh()
        self.assertEqual(index.catalog['group/unit/src/tool.py']['project'], 'group/unit')
        self.assertNotIn('group/unit/node_modules/package.js', index.catalog)

    def test_targeted_followup_and_scope(self):
        self.add_code()
        session, model = self.session(), FixtureModel()
        first = session.analyze(model, '概览', {}).personal
        self.assertFalse(session.index.search('TARGETMARK'))
        history = {'用户目标': '概览', '已有发言': [{'role': '行业分析', 'answer': '无关历史'*30000}]}
        result = session.analyze(model, '核查 TARGETMARK', history).personal
        self.assertEqual(result['trace']['phase'], 'focused')
        self.assertEqual(len(result['trace']['opened']), 1)
        self.assertIn('TARGETMARK', result['claims'][0]['quote'])
        self.assertEqual(first['trace']['index_stats']['parsed'], 12)
        self.assertEqual(len(session.analyze(model, '核查 TARGETMARK', history).personal['trace']['opened']), 0)
        self.assertNotIn('无关历史', str(model.inputs))
        self.assertNotIn(str(self.root), str(model.inputs))
        self.assertLessEqual(len(model.inputs[0]['文件']), 32)

    def test_overview_preserves_first_claim_without_repeating_search(self):
        self.add_code()
        model = FixtureModel(supplement=True)
        result = self.session().analyze(model, '概览', {}).personal
        self.assertEqual(model.profiles, 1)
        self.assertFalse(result['trace'].get('supplement_failed',False))
        self.assertIn('CVOLD', result['claims'][0]['quote'])

    def test_explicit_filename_skips_probes(self):
        self.add_code()
        session = self.session()
        session.analyze(FixtureModel(), '概览', {})
        details = session.analyze(FixtureModel(), '请核查 f28.py 的代码', {}).personal
        self.assertEqual(details['trace']['index_stats']['probe_bytes'], 0)
        self.assertEqual(len(details['trace']['opened']), 1)
        self.assertEqual([s['display_path'] for s in details['sources'] if 'display_path' in s], ['资料/f28.py'])
        self.assertIn('TARGETMARK', details['claims'][0]['quote'])

    def test_folder_and_supplement_stay_in_scope(self):
        for name in ('课程甲作业', '课程乙作业'):
            folder = self.root / name
            folder.mkdir()
            (folder/'network.py').write_text('def training(): pass', encoding='utf8')
            (folder/'notes.md').write_text('数据加载过程与模型验证', encoding='utf8')
        session = self.session()
        session.prepare()
        idx = session.index
        opened = idx.expand(['核查课程甲作业的 training 实现', 'training'])
        self.assertTrue(opened)
        self.assertTrue(all('/课程甲作业/' in f for f in opened))
        idx.expand(['notes.md'], supplemental=True)
        hits = idx.search('数据加载', focused=True)
        self.assertTrue(hits)
        self.assertTrue(all('/课程甲作业/' in f['path'] for f in hits))
        # A new question resets the scope. No supplement can silently widen it.
        idx.expand(['课程乙作业/network.py', 'notes.md'])
        idx.expand(['notes.md'], supplemental=True)
        self.assertFalse(idx.search('数据加载', focused=True))
        self.assertIn('课程乙作业/network.py', idx.search('training', focused=True)[0]['path'])

    def test_dispatched_check_bounds_discussion(self):
        self.add_code()
        session, model = self.session(), FixtureModel()
        history = {'用户目标': '职业选择', '已有发言': [{'role': '职业匹配', 'answer': '岗位'*5000}]*10,
                   '调度指令': {'intent': 'verify_skill', 'id': 'T1', 'question': '核查 TARGETMARK'}}
        result = session.analyze(model, '核查 TARGETMARK', history).personal
        self.assertEqual(result['trace']['phase'], 'focused')
        self.assertIn('TARGETMARK', result['claims'][0]['quote'])
        messages = next(data['相关讨论'] for data in model.inputs if '相关讨论' in data)
        self.assertEqual(len(messages), 3)
        self.assertTrue(all(len(row['summary']) <= 240 for row in messages))

    def test_multiple_attachments_share_one_budget(self):
        self.add_code()
        resources = [dict(location=str(f), category='project') for f in sorted(self.root.glob('*.py'))[:16]]
        result = PersonalSession(resources=resources, cache_dir=self.cache).analyze(
            FixtureModel(), '概览', {}).personal
        self.assertEqual(result['trace']['index_stats']['parsed'], 12)
        self.assertEqual(result['trace']['index_stats']['deferred'], 4)

    def test_cropped_lines_deduplication_and_limits(self):
        body = 'start\n'+'普通文字\n'*470+'TARGETMARK\nend'
        base = dict(path='file.md', id='E1', start=50, text=body, page=2)
        piece = window(base, ['targetmark'], 200)
        self.assertIn('TARGETMARK', piece['text'])
        self.assertIn(piece['text'], body)
        self.assertEqual(piece['start'], 50+body[:piece['offset']].count('\n'))
        self.assertEqual(piece['end'], 50+body.count('\n'))
        self.assertNotEqual(piece['id'], window(base, ['start'], 200)['id'])
        rows = [dict(base, path=str(i), id=str(i), text=str(i//2)+'x'*3500) for i in range(30)]
        for overview, count, cap in [(True, 8, 9000), (False, 4, 4200)]:
            selected = select(rows, [], Limits(overview_files=12,source_limit=8,evidence_chars=9000), overview)
            self.assertEqual(len(selected), count)
            self.assertEqual(sum(len(s['text']) for s in selected), cap)
            self.assertEqual(len({s['text'][0] for s in selected}), count)

    def test_cancel_rolls_back_partial_index(self):
        index = MaterialIndex(self.root, self.cache)
        index.refresh()
        def interrupted(*args):
            yield 1, 1, '', 'CVOLD', False
            raise RunStopped()
        with patch('jnit.personal.index.chunks', interrupted), self.assertRaises(RunStopped):
            index.read([self.cv.name])
        self.assertFalse(index.search('CVOLD'))
        index.read([self.cv.name])
        self.assertTrue(index.search('CVOLD'))

    def test_generation_failure_does_not_fabricate_a_claim(self):
        model = Mock(spec=['ask'])
        model.ask.side_effect = [dict(groups=[], queries=[]), RuntimeError('length')]
        reply = self.session().analyze(model, '概览', {})
        self.assertTrue(reply.personal['trace']['generation_failed'])
        self.assertEqual(reply.artifact['status'], 'partial')
        self.assertFalse(reply.personal['claims'])
        self.assertTrue(reply.personal['sources'])

    def test_web_single_and_followup(self):
        import server
        self.add_code()
        def submit(**params):
            res = client.post('/api/runs', json=dict(start_analysis=True, role='个人分析', **params))
            self.assertEqual(res.status_code, 202, res.get_json())
            url = '/api/runs/' + res.get_json()['id']
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                job = client.get(url).get_json()
                if job['status'] != 'running':
                    self.assertEqual(job['status'], 'single_completed', job.get('error'))
                    return job
                time.sleep(.02)
            self.fail('server worker timeout')
        with patch.object(server, 'PersonalSession', side_effect=lambda **kw: PersonalSession(cache_dir=self.cache, **kw)):
            client = server.create_app(FixtureModel).test_client()
            first = submit(goal='个人概览', materials=str(self.root))
            second = submit(goal='核查 TARGETMARK', parent_id=first['id'])
            details = second['turns'][0]['personal']
            self.assertEqual(details['trace']['phase'], 'focused')
            self.assertEqual(details['trace']['index_stats']['reused'], 12)
            self.assertIn('TARGETMARK', details['claims'][0]['quote'])


class OutputTests(unittest.TestCase):
    def setUp(self):
        self.model = Model.__new__(Model)
        self.model.name = 'deepseek-flash'
        self.model.url = 'https://example.invalid'
        self.model.key = 'fixture'
        self.model.calls = []

    @staticmethod
    def response(reason, content):
        response = Mock(status_code=200, ok=True)
        response.json.return_value = dict(choices=[dict(finish_reason=reason, message=dict(content=content))],
                                          usage=dict(total_tokens=10))
        return response

    @patch('jnit.model.requests.post')
    def test_length_retries_once_even_for_parseable_json(self, post):
        post.side_effect = [self.response('length', '{"claims":[{}]}'), self.response('stop', '{"claims":[]}')]
        value = self.model.ask_personal('profile', '系统', {})
        self.assertEqual(value, {'claims': []})
        requests = [call.kwargs['json'] for call in post.call_args_list]
        self.assertEqual([r['max_tokens'] for r in requests], [6496, 8896])
        self.assertEqual(requests[0]['thinking']['type'], 'enabled')
        self.assertIn('上次输出不完整', requests[1]['messages'][0]['content'])
        self.assertEqual(sum(c['usage']['total_tokens'] for c in self.model.calls), 20)

    @patch('jnit.model.requests.post')
    def test_malformed_json_stops_after_retry(self, post):
        post.side_effect = [self.response('stop', '{"claims":'), self.response('stop', '{"other":1}')]
        with self.assertRaises(RuntimeError):
            self.model.ask_personal('profile', 'prompt', {})
        self.assertEqual(post.call_count, 2)

    @patch('jnit.model.requests.post')
    def test_other_roles_keep_settings(self, post):
        post.return_value = self.response('stop', json.dumps({'ok': True}))
        self.assertEqual(self.model.ask('prompt', {}), {'ok': True})
        req = post.call_args.kwargs['json']
        self.assertEqual(req['reasoning_effort'], 'high')
        self.assertEqual(req['max_tokens'], 6096)


if __name__ == '__main__':
    unittest.main()
