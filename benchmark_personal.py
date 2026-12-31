"""Offline, synthetic comparison of personal-analysis input volume. No API or personal files."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter


class Recorder:
    def __init__(self):
        self.sizes = []

    def ask(self, system, data):
        self.sizes.append(len(system) + len(json.dumps(data, ensure_ascii=False, separators=(',', ':'))))
        if 'checks' in data:
            return {'verdicts': [{'index': c['index'], 'verdict': 'supported'} for c in data['checks']]}
        if '本轮材料' in data:
            mark = '本人负责数据清洗和异常检测'
            for key, src in data['本轮材料'].items():
                if mark in src['text']:
                    return {'claims': [dict(source=key, fact=mark, quote=mark)]}
            return {'claims': []}
        return {'queries': [], 'groups': []}


def main():
    if len(sys.argv) == 2:
        sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
    from jnit.personal import PersonalSession
    goal = '个人画像：归纳项目经历、数据清洗和实验结果。'
    with TemporaryDirectory() as temp:
        root = Path(temp) / '材料'
        root.mkdir()
        (root / '简历.md').write_text('本人负责数据清洗和异常检测。', encoding='utf-8')
        for i in range(10):
            folder = root / f'项目{i:02}'
            folder.mkdir()
            for j in range(20):
                path = folder / ('README.md' if j == 0 else f'实验记录{j:02}.md')
                body = ''.join(f'项目{i} 实验{j} 第{k}轮：数据清洗、分组和异常检测，记录实验结果及测试样本。\n'
                               for k in range(65))
                path.write_text(body, encoding='utf-8')
        for run in ('cold', 'warm'):
            model = Recorder()
            start = perf_counter()
            session = PersonalSession(root, cache_dir=Path(temp) / 'cache')
            result = session.analyze(model, goal, {'用户目标': goal, '已有发言': []}).personal
            trace = result['trace']
            stats = trace['index_stats']
            print(json.dumps(dict(run=run, files=201, parsed=stats.get('parsed'),
                                  reused=stats.get('reused'), bytes_read=stats.get('read_bytes'),
                                  claims=len(result['claims']), snippets=trace['local_hits'],
                                  request_chars=model.sizes, chars=sum(model.sizes),
                                  seconds=round(perf_counter()-start, 3))))


if __name__ == '__main__':
    main()
