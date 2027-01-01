"""Run four real standalone cases through the project scheduler. Uses paid DeepSeek API."""
if __package__:
    from ._bootstrap import ROOT
else:
    from _bootstrap import ROOT
import argparse
import json
import time
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import requests

from jnit.model import Model
from jnit.scheduler import run


QUESTIONS = {
    "job-agent": ("职业匹配", "我想了解智能体应用开发工程师，先不限制城市、学历或招聘阶段。请在指定网站检索科技企业和国企的岗位，给出有原文的岗位样本、真实工作任务和门槛。工具调用、容器部署是工作职责还是必需条件？"),
    "job-rank": ("职业匹配", "搜索推荐算法工程师具体做什么？请在指定网站查不同企业真实岗位，区分搜索和推荐，列岗位样本、工作场景、要求和技能。出现 Agent 就是智能体开发岗吗？不限城市、学历与招聘阶段。"),
    "industry-agent": ("行业分析", "请在指定网站核查电商商家智能体的落地案例，如库存、商品上架和运营，有什么实际限制？这些证据能证明电商智能体开发岗位同比增长吗？请核查招聘数据，说明对方向选择的影响。"),
    "industry-rank": ("行业分析", "请在指定网站找电商平台的商品搜索推荐算法具体案例，核查向量召回、排序实际怎样使用，有何限制？请核查同口径招聘数据，能否证明电商搜推岗位比智能体开发更多？"),
}

RESTRICTED = {
    "only-telecom": ("职业匹配", "只查中国电信招聘。J04 和 J05 核对人工智能应用开发工程师岗位，RAG、FastAPI、Docker 分别在职责还是硬门槛？只列有原文的例子，区分每个岗位的学历、届别。"),
    "only-taobao": ("行业分析", "I03 核查淘宝、天猫的商品搜索算法是否使用向量召回，结合平台的算法原理说明区分文字搜索和图搜，给出具体证据。"),
}
SITES = {"only-telecom": ["job.chinatelecom.com.cn"], "only-taobao": ["terms.alicdn.com"]}


def balance(model):
    if model.url != 'https://api.deepseek.com/v1':
        return None
    try:
        resp = requests.get('https://api.deepseek.com/user/balance',
                            headers={'Authorization': 'Bearer ' + model.key},
                            allow_redirects=False, timeout=(6, 12))
        return next((Decimal(i['total_balance']) for i in resp.json()['balance_infos']
                     if i['currency'] == 'CNY'), None)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=['all', 'restricted', *QUESTIONS, *RESTRICTED])
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    folder = args.output or Path('runs') / datetime.now().strftime('sites-%Y%m%d-%H%M%S')
    folder.mkdir(parents=True, exist_ok=True)
    for case, (role, question) in {**QUESTIONS, **RESTRICTED}.items():
        if args.case not in (case, 'restricted' if case in RESTRICTED else 'all'):
            continue
        model = Model()
        if case in SITES:
            model.site_settings = {role: SITES[case]}
        before = balance(model)
        start = time.perf_counter()
        stamp = datetime.now().astimezone().isoformat(timespec='seconds')
        result = run(model, question, role=role)
        duration = round(time.perf_counter() - start, 2)
        after = balance(model)
        fee = str(before - after) if before is not None and after is not None else None
        calls = result['calls']
        trace = (result['turns'] or [{}])[0].get('artifact', {}).get('search_trace', {})
        stats = dict(at=stamp, model=model.name, status=result['status'], elapsed=duration,
                     balance_delta_cny=fee, input_tokens=sum(c.get('usage',{}).get('prompt_tokens',0) for c in calls),
                     output_tokens=sum(c.get('usage',{}).get('completion_tokens',0) for c in calls),
                     truncated=sum(c.get('finish_reason')=='length' for c in calls),
                     searches=len(trace.get('queries',[])), selected=trace.get('selected',0),
                     verified=trace.get('verified_sources',0))
        result['metrics'] = stats
        result['site_settings'] = getattr(model, "site_settings", {})
        (folder / (case+'.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
        print(case, stats, result.get('error',''), flush=True)
        if any(c.get('http_status') in (401, 402, 403) or c.get('error') == 'network_error' for c in calls):
            break


if __name__ == '__main__':
    main()
