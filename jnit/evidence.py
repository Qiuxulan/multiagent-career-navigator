from .common import clean


def _ids(value):
    return [x for x in value if isinstance(x,str)][:8] if isinstance(value,list) else []

def verify(raw,sources,inherited=None):
    accepted,blocked=[],[]
    citable=dict(inherited or {})
    citable.update(sources)
    for index,claim in enumerate(raw[:16] if isinstance(raw,list) else []):
        if not isinstance(claim,dict):
            continue
        key=str(claim.get('id',''))
        src=citable.get(key,{})
        quote=str(claim.get('quote','')).strip()
        fact=str(claim.get('fact','')).strip()
        why=''
        if index>=3: why='本轮最多提交三条判断'
        elif not src: why='来源编号未提供'
        elif src['kind']=='摘要': why='搜索摘要，未取得网页正文'
        elif len(clean(quote))<3 or clean(quote) not in clean(src['text']): why='原句无法定位'
        elif not fact: why='缺少判断'
        row=dict(id=key,quote=quote,fact=fact,reason=why or '原句可定位')
        if not why:
            offsets=[i for i,ch in enumerate(src['text']) if not ch.isspace()]
            start=clean(src['text']).find(clean(quote))
            row.update(start=offsets[start],end=offsets[start+len(clean(quote))-1]+1,
                       kind='用户自述' if src['kind']=='用户自述' else '来源支持的判断',
                       depends_on=_ids(claim.get('depends_on')),revises=_ids(claim.get('revises')),
                       challenges=_ids(claim.get('challenges')))
        (blocked if why else accepted).append(row)
    return accepted,blocked


def review(api, candidates, sources, role, task, current):
    if not candidates or not getattr(api,'semantic_review',False):
        return candidates,[]
    active={x['claim_id']:x['fact'] for row in current for x in row['accepted'] if 'claim_id' in x}
    payload=[dict(index=i,判断=x['fact'],引文=x['quote'],来源=sources[x['id']]['kind'],
                  标题=sources[x['id']].get('title',''),
                  来源日期=sources[x['id']].get('date'),
                  邻近原文=sources[x['id']]['text'][max(0,x['start']-220):x['end']+220],
                  被质疑判断={k:active[k] for k in x['challenges'] if k in active})
             for i,x in enumerate(candidates)]
    try:
        rows=api.ask('你是证据审查器。独立检查引文是否直接支持判断、判断是否回应任务。'
                     '自述不能推出已验证能力，招聘单例不能代表市场，提到技术不代表必需。'
                     '缺乏支撑填 unknown，明确矛盾或无关填 rejected，支持填 supported。'
                     '仅当两条判断的对象、条件和口径相同且不能同时成立，才在 conflicts 中输出冲突的旧编号。'
                     '返回 {"reviews":[{"index":0,"status":"supported","reason":"说明","conflicts":[]}]}。',
                     dict(角色=role,任务=task,候选=payload),450).get('reviews',[])
    except (RuntimeError, ValueError, KeyError, TypeError):
        rows=[]
    verdicts={x['index']:x for x in rows if isinstance(x,dict) and type(x.get('index')) is int} if isinstance(rows,list) else {}
    passed,blocked=[],[]
    for i,item in enumerate(candidates):
        verdict=verdicts.get(i,{})
        if verdict.get('status')=='supported':
            item['reason']='原句可定位，语义审查通过'
            item['confirmed_conflicts']=sorted(set(_ids(verdict.get('conflicts')))
                                              & set(payload[i]['被质疑判断']))
            passed.append(item)
        else:
            item.update(status='rejected' if verdict.get('status')=='rejected' else 'unknown',
                        reason=str(verdict.get('reason') or '语义审查未确认')[:180])
            blocked.append(item)
    return passed,blocked
