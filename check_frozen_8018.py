"""Independent checks of dialogue turns on the exact material retrieved in release.
This replay freezes the order of speakers and all non-conversation artifacts."""
import json,copy,time
from pathlib import Path
from jnit.discourse import exchange,work_limit
from jnit.edition import prepare
from jnit.model import Model
base=Path('runs/coop_v5')
def records(tag):
    folder=base/tag
    for evt in (folder/'events.jsonl').read_text('utf8').splitlines():
        item=json.loads(evt)
        if 'round' in item:
            yield json.loads((folder/'rooms'/(item['id']+'.json')).read_text('utf8'))
def main():
    model=Model()
    old={}
    out=base/'frozen'
    out.mkdir(exist_ok=True)
    changes={}
    log=[]
    for i,r in enumerate(records('release')):
        c=r["coordination"]
        nodes=c["evidence"]["nodes"]
        prior=[]
        for a in c["artifacts"]:
            key=a["id"]
            if key in changes:a.update(changes[key])
            elif a.get("forum"):
                t=next(t for t in r['turns'] if t['artifact']['id']==key)
                allowed=[k for k,v in nodes.items() if v.get('state') in ('supported','assumed') and not v.get('held') and v.get('turn',0)<t['turn']]
                state={"artifacts":prior,"decision_refs":allowed}
                data={"用户目标":r["root_goal"],"协作状态":state}
                start=time.monotonic()
                m=len(model.calls)
                ans=exchange(model,t['dispatch'],data).artifact
                line=ans["brief"]
                delta=dict(forum=ans["forum"],speaker_text=line)
                changes[key]=delta
                a.update(delta)
                b=next((z['learning']['budget'] for z in reversed(prior) if z.get('learning',{}).get('routes')),None)
                calls=model.calls[m:]
                log.append(dict(turn=t["turn"],role=t["role"],quote=line,refs=ans["forum"]["refs"],limited=work_limit(line,b),fallback=not ans['forum']['fresh'],
                    seconds=round(time.monotonic()-start,3),truncated=sum(z.get("finish_reason")=="length" for z in calls),
                    tokens=sum(v.get('usage',{}).get('total_tokens',0) for v in calls)))
                print(t['turn'],log[-1]['tokens'],log[-1]['limited'],line[:26],flush=True)
                (out/'dialogue.json').write_text(json.dumps(log,ensure_ascii=False,indent=1),'utf8')
            prior.append(a)
        # Do not replace or re-vote published decisions. Render the real release
        # with the latest filters, leaving the frozen dialogue checks independent.
        rr=next(row for j,row in enumerate(records('release')) if j==i)
        topic=['first','question','discussion','preference','question','time','horizon','explore','history'][i]
        prepare(rr,old,{'kind':topic},i!=0)
        old=rr
    rep=old['report']
    (out/'edition.json').write_text(json.dumps({k:rep[k] for k in ('revision','edition','sections')},ensure_ascii=False),'utf8')
    print('total',sum(v['tokens'] for v in log),'guards',sum(v['fallback'] for v in log),rep['edition']['checks'])
if __name__=='__main__':main()
