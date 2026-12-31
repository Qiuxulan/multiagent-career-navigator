"""Serial recovery utility for the nine registered runs. Never overwrite an attempt."""
from benchmark_agenda import Frozen,ROOT,LIMITS,FOLDER,write,read,filehash
from jnit.scheduler import run
from jnit.dialog import Room
from jnit.personal import PersonalSession
from pathlib import Path
from time import perf_counter
import argparse

def resume(name, dry=False):
    pre=read(ROOT/"pre.json")
    assert name in [s+p for s in pre["cases"] for p in pre["policies"]]
    assert pre["snapshot"]==filehash(ROOT/"freeze.json")
    assert all(filehash(Path(k))==h for k,h in pre["code"].items() if k.replace("\\","/")!="jnit/scheduler.py")
    out=ROOT/name
    prior=sorted(out.glob("resume-??.json"))
    old=read(prior[-1] if prior else out/"result.json")
    if old["status"]!="error":return True
    model=Frozen()
    assert model.name==pre["model"]
    model.page_cache={x["fingerprint"]:x["text"] for pages in model.snapshot.values() for x in pages}
    model.reads=old['reads']
    if dry:
        from jnit.agenda import Agenda
        from jnit.restore import restore
        c=Agenda(old["goal"],0,old["coordination"]["policy"])
        t=restore(c,Room(c.goal),model,old,{})
        print(name,t['intent'],len(c.artifacts))
        return True
    box=Room(old['goal'])
    events=old["interventions"]
    def hook(c,box,t):
        if events:return
        a=t['artifact']
        if name.startswith("S3") and t["role"]=="职业匹配" and a.get("sources") and a.get("findings"):
            c.graph.observe(c,dict(statement="所有搜推实习都要求硕士。",owner="职业匹配",sources=model.snapshot["X"]))
            events.append(dict(after=t["turn"],kind="assertion",id="O1"))
    def done(t):
        write(out/f"cont{len(prior)+1}-t{t['turn']}.json",dict(turn=t,interventions=events,calls=model.calls))
        print(name,t['turn'],t['dispatch']['intent'],len(model.calls),flush=True)
    begin=perf_counter()
    checkpoint=old
    if old["metrics"]["input"]==0 and len(old["turns"])==1 and not old["turns"][0]["artifact"]["findings"]:
        checkpoint=None
        model.calls.extend(old["calls"])
    p=PersonalSession(str(FOLDER),state=old['personal'] if checkpoint else None,cache_dir=out)
    r=run(model,old['goal'],policy=old["coordination"]["policy"],personal=p,inbox=box,
          checkpoint=checkpoint,after_artifact=hook,on_turn=done,**LIMITS)
    if not checkpoint:r["attempts"]=old["attempts"]+r["attempts"]
    r.update(trial=name,interventions=events,reads=model.reads,elapsed=round(old["elapsed"]+perf_counter()-begin,3))
    r["metrics"]["seconds"]=round(old['metrics']['seconds']+r['metrics']['seconds'],3)
    write(out/f"resume-{len(prior)+1:02d}.json",r)
    print(name,r["status"],r.get('error',''),r["metrics"],flush=True)
    return r["status"]!="error"

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("names",nargs="+")
    parser.add_argument("--dry",action="store_true")
    args=parser.parse_args()
    for n in args.names:
        if not resume(n,args.dry):break
