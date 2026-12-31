"""Replay the same group prompt, material folder and three milestone events in a fresh Room."""
import argparse
import json
import time
import hashlib
from pathlib import Path
from datetime import datetime
from jnit.agenda import J,I,L
from jnit.dialog import Room
from jnit.edition import prepare
from jnit.model import Model
from jnit.scheduler import run

GOAL = ("我是大三学生，最近想找数据分析或数据开发实习，也在考虑连锁零售企业。我会一些 SQL，做过数据清洗，"
        "Python 还不熟，每周能到岗三天。结合我上传的项目和课程、实际在招岗位、零售行业 AI 自动报表的发展，"
        "帮我比较这两个方向，主投哪个，另一个留作什么备选？我有6周，每周8小时，想做一个面试可演示的作品，"
        "请给两条路线和验收标准。")
EVENTS = {
    J: ("能不能去官网捞几条还在招的，看看是不是都得会写 Python？",""),
    I: ("哪些连锁商超已经把日报交给机器做了？帮我找几家有出处的。",I),
    L: ("现在确定只有4周，每周6小时，就按这个重新排。",""),
}
def dump(p, data):
    tmp=p.with_suffix(".part")
    tmp.write_text(json.dumps(data,ensure_ascii=False,default=str),encoding="utf8")
    tmp.replace(p)

def main(arm, batch, source, resume=False):
    if arm not in "ABCD" or len(arm)!=1 or not batch.replace("-","").isalnum():
        raise ValueError("invalid batch or arm")
    m=Model()
    if not m.name.startswith("deepseek") or m.url.split("/")[2]!="api.deepseek.com":
        raise ValueError("expected official DeepSeek endpoint")
    m.reasoning_effort="medium"
    m.intent_router=arm!="A"
    m.trial_arm=arm
    m.experiment_log=[]
    if arm in "CD":
        from jnit.trial_policy import select_task
        m.select_ready_task=select_task
    if arm=="D":
        from jnit.trial_policy import review_tools
        m.trial_review=review_tools
    old=json.loads(Path(source).read_text(encoding="utf8"))
    resources=old["resources"]
    m.site_settings=old.get("site_settings",{})
    folder=Path(resources[0]["location"])
    files=sorted(v for v in folder.rglob("*") if v.is_file())
    assert len(resources)==1 and len(files)==2000
    h=hashlib.sha256()
    for f in files:
        stat=f.stat()
        h.update(f"{f.relative_to(folder)}|{stat.st_size}|{stat.st_mtime_ns}\n".encode())
    out=Path("runs")/batch/arm
    out.mkdir(parents=True,exist_ok=resume)
    box=Room(GOAL)
    sent=[]
    meta=dict(arm=arm,model=m.name,requested="medium",documented_mapping="high",intent_router=m.intent_router,
              files=len(files),manifest=h.hexdigest(),started=datetime.now().isoformat(),site_settings=m.site_settings,
              goal=GOAL,events={role:list(value) for role,value in EVENTS.items()},limit=26,token_limit=320000)
    previous=None
    running=0
    personal=None
    if resume:
        from jnit.personal import PersonalSession
        previous=json.loads((out/"result.json").read_text(encoding="utf8"))
        if previous["status"]!="error" or any(previous["trial"][k]!=v for k,v in meta.items() if k!="started"):
            raise ValueError("只能在同一材料和实验配置下恢复中断的场次")
        meta=previous["trial"]
        running=previous["wall_seconds"]
        sent=list(previous["interventions"])
        m.experiment_log=list(previous["experiment_log"])
        copies=list(out.glob("interrupted-*.json"))
        dump(out/("interrupted-%02d.json"%(len(copies)+1)),previous)
        personal=PersonalSession(state=previous["personal"],resources=resources)
        personal.prepare()  # A resumed non-personal task must keep the material overview.
        m.page_cache={v["fingerprint"]:v["text"] for t in previous["turns"]
                      for v in t["artifact"].get("sources",[]) if v.get("fingerprint") and v.get("text")}
    else:
        dump(out/"setup.json",meta)
    start=time.perf_counter()
    def after(c,channel,t):
        role=t["role"]
        if role in EVENTS and not any(x["role"]==role for x in sent) and not t.get("receipt_only") and not t["artifact"].get("council") and not t["dispatch"].get("event"):
            msg,target=EVENTS[role]
            channel.submit(msg,target,intent_router=m.intent_router)
            sent.append(dict(turn=t["turn"],role=role,target=target,text=msg))
            dump(out/"interventions.json",sent)
        if hasattr(m,"trial_review"):
            m.trial_review(m,c,t)
    def checkpoint(t):
        dump(out/("turn%02d.json"%t["turn"]),t)
        dump(out/"calls.json",m.calls)
        dump(out/"policy.json",m.experiment_log)
        print(arm,t["turn"],t["role"],t["artifact"]["intent"],"->",t.get("next_role"),
              round(time.perf_counter()-start,1),len(m.calls),flush=True)
    print(arm,len(files),h.hexdigest()[:10],m.name,flush=True)
    r=run(m,GOAL,max_turns=meta["limit"],policy="quality",strategy="dynamic",token_limit=meta["token_limit"],
          inbox=box,resources=resources,personal=personal,checkpoint=previous,on_turn=checkpoint,after_artifact=after)
    r.update(trial=meta,experiment_log=m.experiment_log,interventions=sent,wall_seconds=running+time.perf_counter()-start)
    r["metrics"]["seconds"]=round(r["wall_seconds"],3)
    dump(out/"result.json",r)
    prepare(r,{},None,False)
    dump(out/"result.json",r)
    print(arm,r["status"],r["metrics"],flush=True)
if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("arm",choices=list("ABCD"))
    ap.add_argument("source",type=Path,help="existing room JSON, only its folder and site settings are read")
    ap.add_argument("--batch",default="routing-abcd")
    ap.add_argument("--resume",action="store_true",help="continue from the interrupted task, preserving all prior attempts")
    args=ap.parse_args()
    main(args.arm,args.batch,args.source,args.resume)
