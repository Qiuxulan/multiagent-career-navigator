"""Run from the project root. Jobs are independent. Safe to resume after an interruption."""
from concurrent.futures import ThreadPoolExecutor,as_completed
import sys,json,time,random,os,datetime
os.environ.pop("SSLKEYLOGFILE",None)
from pathlib import Path
from threading import Event
from collections import Counter
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from samples import cases,docs
from jnit.model import Model, ServiceUnavailable
from jnit.peer_review import assess,compact,fingerprint,ROLES,legacy
from jnit.scheduler import metrics
here=Path(__file__).resolve().parent
root=here.parents[1]
dest=root/'runs'/'peer_v1'
rows=cases()
halt=Event()

def baseline(who):
    return '\n'.join((here/(name+'.md')).read_text('utf8').strip() for name in ("shared",ROLES[who]))+'\n'
def commit(file,data):
    temp=file.with_suffix('.part')
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=1),'utf8')
    temp.replace(file)
def stamp():
    return datetime.datetime.now().isoformat(timespec="milliseconds")
def freeze():
    dest.mkdir(exist_ok=True,parents=True)
    files=[here/'samples.py',here/'run.py',*sorted(here.glob("*.md")),root/"jnit/peer_review.py",root/"jnit/proof.py",*sorted((root/"jnit/prompts").glob("*.md"))]
    files=[f for f in files if f.name!='README.md']
    config=dict(cases=rows,documents=docs,seed=8014,methods="ABC",repeats=3,model=Model().name,
                code={f.relative_to(root).as_posix():fingerprint(f.read_text('utf8')) for f in files},
                protocol="11 positive, 15 negative per repeat. Flag=challenge/qualify/request. A empty=silence. Invalid counts as failed detection, not a pass. Verify substantive correction independently. Include all calls, charge retries. No external retrieval.")
    path=dest/"frozen.json"
    if path.is_file():
        if compact(json.loads(path.read_text("utf8")))!=compact(config):raise ValueError('experiment version mismatch')
    else:commit(path,config)
    print('version',fingerprint(config),config["model"],len(rows),flush=True)
def test_one(job):
    mode,k,rep=job
    file=dest/f"{mode}_{k}_{rep}.json"
    if halt.is_set():return
    if file.exists():
        prev=json.loads(file.read_text("utf8"))
        if not prev.get("error"):return
        # Keep failed attempts out of the denominator and account for any billable tokens.
        errors=dest/"errors"
        errors.mkdir(exist_ok=True)
        file.rename(errors/(file.stem+"_"+str(time.time_ns())+".json"))
    item=rows[k]["item"]
    model=Model()
    start=time.monotonic()
    obj=dict(mode=mode,id=k,rep=rep,started=stamp())
    try:
        obj["result"]=assess(model,item,docs,mode,baseline(item["adjacent"]))
    except Exception as exc:
        obj["error"]=type(exc).__name__
        if isinstance(exc,ServiceUnavailable) or any(x.get("error")=="network_error" for x in model.calls):halt.set()
    obj.update(ended=stamp(),metrics=metrics(model.calls,time.monotonic()-start),calls=model.calls)
    commit(file,obj)
    return obj
def main():
    freeze()
    for row in rows.values():legacy(row['item'],docs)
    if '--validate' in sys.argv:return
    begin=time.monotonic()
    rng=random.Random(8014)
    jobs=[]
    for n in range(1,4):
        batch=[(m,k,n)for m in 'ABC' for k in rows]
        rng.shuffle(batch)
        jobs+=batch
    print('started',stamp(),flush=True)
    stats=Counter()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=[pool.submit(test_one,j)for j in jobs]
        for task in as_completed(results):
            row=task.result()
            if row:
                val=row.get("result",{}).get("verdict",row.get("error"))
                stats[val]+=1
                if sum(stats.values())%15==0 or row.get('error') or sum(stats.values())<=3:print(sum(stats.values()),stats,round(time.monotonic()-begin,1),flush=True)
                if sum(stats[k] for k in ('RuntimeError','INVALID','TypeError','KeyError'))>=5:halt.set()
    print("end",stamp(),stats,round(time.monotonic()-begin,2),flush=True)
    from score import report
    report(dest)
    if halt.is_set():raise SystemExit("Connection failed. Run again to resume.")
if __name__=='__main__':main()
