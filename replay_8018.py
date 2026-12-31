"""Isolated replay of the authorized 8018 history. No unshared thread data is loaded."""
from pathlib import Path
import os
import json,uuid,sys,time
import server
from jnit.scheduler import run
from jnit.proof import P,J,I,L
from jnit.dialog import classify
ROOT=Path('runs/coop_v5')
def read(p):return json.loads(p.read_text('utf8'))
def inputs():
    s=read((Path("runs/rooms") / (os.environ["JNIT_REPLAY_ROOM"] + ".json")))
    chain=[s]
    while s.get('parent_id'):
        s=read(Path('runs/rooms')/(s['parent_id']+'.json'))
        chain.insert(0,s)
    assert len(chain)==9 and len(chain[-1]['feedback'])==13
    return chain
def main():
    raw=inputs()
    data=raw[-1]['feedback']
    exp=ROOT/sys.argv[1]
    start=int(sys.argv[2]) if len(sys.argv)>2 else 0
    exp.mkdir(parents=True,exist_ok=start>0)
    app=server.create_app(archive_dir=exp/'rooms')
    def log(**d):
        with (exp/'events.jsonl').open('a',encoding='utf8')as f:f.write(json.dumps(d,ensure_ascii=False)+'\n')
        print(d,flush=True)
    jid=None
    if start:
        jid=[json.loads(s)['id']for s in (exp/'events.jsonl').read_text('utf8').splitlines() if json.loads(s).get('round')==start-1][-1]
    def api(data=None,end=""):
        c=app.test_client()
        path="/api/runs"
        if data is None:r=c.get(path+'/'+jid+end)
        elif "start_analysis" in data:r=c.post(path,json=data)
        else:r=c.post(path+'/'+jid+'/messages',json=data)
        if r.status_code not in (200,202):raise RuntimeError(r.status_code,r.get_json().get('error'))
        return r.get_json()
    def trace():return dict(client_id=uuid.uuid4().hex,input='picker')
    def private(ix,role,within):
        before=api().get("report")
        ids=api(dict(type="private",to=[role],text=data[ix]['text']))["ids"]
        for _ in range(400):
            item=next(d for d in api(end='/inbox')['threads'][role]if d['id'] in ids)
            if item['state']!='生成中':break
            time.sleep(.15)
        cur=api()
        log(dm=ix,shared_before=bool(item['shared']),unchanged=before==cur.get("report"),usage=cur['private_costs'][-1:],status=item["state"])
        if within:api(dict(type='share',target=role,id=item['id'],text=data[ix]['text']))
        return dict(id=item['id'],role=role)
    sent=set()
    def after(c,box,t):
        key=t["dispatch"]["intent"]
        if step==0:
            ix=dict(profile_overview=0,compare_roles=1,check_requirements=1,draft_path=2).get(key)
        elif step==5:ix=dict(feedback_reschedule=8,feedback_redesign=8,feedback_revise_profile=9).get(key)
        else:return
        if ix is None or ix in sent:return
        sent.add(ix)
        if ix in (0,8):private(ix,L if ix==0 else P,True)
        else:api(dict(type="public",text=data[ix]["text"],target=data[ix]['target'],mention_trace=trace()))
        log(post=ix,after=t['turn'])
    server.run=lambda *a,**k:run(*a,**k,after_artifact=after)
    for step in range(start,9):
        params=dict(start_analysis=True,max_turns=32,pace="auto")
        if step==0:params.update(goal=raw[0]['goal'],resources=raw[0]['resources'],site_settings=raw[0]['site_settings'])
        else:
            ix=[None,3,4,5,6,7,10,11,12][step]
            params.update(parent_id=jid,goal=data[ix]['text'],mention=data[ix]['target'])
            if params['mention']:params['mention_trace']=trace()
            if ix==5:params['share_origin']=private(ix,P,False)
        jid=api(params)["id"]
        printed=0
        for _ in range(2200):
            r=api()
            for t in r["turns"][printed:]:
                m=t["metrics"]["actor"]
                print(step,t["turn"],t.get("speaker"),t["dispatch"]["intent"],m['input']+m['output'],m['seconds'],flush=True)
            printed=len(r["turns"])
            if r['status']!='running':break
            time.sleep(.45)
        time.sleep(.4)
        log(round=step,id=jid,status=r['status'],tokens=sum(r.get("metrics",{}).get(k,0)for k in ("input","output")),s=r.get("metrics",{}).get("seconds"),choice=r.get('report',{}).get('council',{}).get('chosen'),error=(r.get("error")or'')[:90])
        if r['status'] not in ('completed','needs_revision'):raise RuntimeError("inspect archive")
    print("in-flight inputs",sorted(sent))
if __name__=="__main__":main()
