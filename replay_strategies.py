"""Run a frozen control-flow comparison. This command makes no API requests."""
import json
from collections import Counter
from unittest.mock import patch

from jnit.orchestrator import run, session
from test_collaboration import Frozen

GOAL='我做过数据库课设，比较后端和数据工程。未来 24 周，每周投入 8 小时。'
CASES={
    '正常协作':(False,None),
    '周期变化':(False,'规划周期改为 16 周'),
    '错误门槛':(True,None),
}
MODES={
    '固定轮询':(True,'rules'),
    '纯规则动态':(False,'rules'),
    '规则加排序':(False,'semantic'),
}


class CountedFixture(Frozen):
    def __init__(self,overclaim,mode):
        super().__init__(overclaim)
        self.scheduler_mode=mode
        self.counts=Counter()

    def ask(self,prompt,data,limit=1100):
        self.counts['模拟生成']+=1
        return super().ask(prompt,data,limit)

    def web(self,query):
        self.counts['模拟搜索']+=1
        return super().web(query)


def main():
    report=[]
    with patch('jnit.orchestrator.search_resources',return_value=[]):
        for case,(error,followup) in CASES.items():
            for mode,(fixed,scheduler) in MODES.items():
                api=CountedFixture(error,scheduler)
                state=session()
                run(state,GOAL,fixed=fixed,api=api)
                if followup:
                    run(state,followup,fixed=fixed,api=api)
                rows=state['records']
                claim_states=Counter(c['status'] for c in state['claims'].values())
                report.append(dict(case=case,mode=mode,
                    roles=[r['role'] for r in rows],statuses=dict(claim_states),
                    refused_overclaim=any(x['fact']=='Redis 是硬门槛' for r in rows for x in r['blocked']),
                    planning=state['planning'],calls=dict(api.counts),
                    end=state['messages'][-1]['end_reason']))
    print(json.dumps(dict(kind='冻结回放',live_tokens=None,rows=report),ensure_ascii=False))


if __name__=='__main__':
    main()
