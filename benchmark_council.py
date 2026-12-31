"""Replay the user walkthrough through the HTTP endpoints with real production models.
Use an isolated room archive. Private content is never written to the event log."""
import json,time,uuid,argparse
from pathlib import Path
import server
from jnit.dialog import Room
from jnit.scheduler import run
from jnit.proof import P,J,I,L

TEXT=[""]+["我最近在准备找实习，做过推荐系统相关的项目，也一直在折腾大模型和智能体。两个方向我都挺感兴趣，但时间有限。你们能结合我做过的东西和企业实际招人的要求，帮我看看先准备哪个更合适吗？","我准备用4周，每周能拿出10小时。","@个人分析 我有点担心把团队的成果算在自己头上。你刚才说的哪些事有材料证明是我做的，哪些只能说明项目做到了？","@职业匹配 能把你说的岗位要求和加分项分开吗？各举一条招聘原文，我想知道哪一项最值得先补。","@行业分析 你举的这些企业里，哪家真的把智能体用到了业务里？这对我做实习作品有什么启发？","我更想投 Agent 应用岗，推荐系统留作备选。","我更想投 Agent 应用岗，推荐系统留作备选。","@学习规划 如果只剩2周、每周6小时，能先做出什么？先别改正式计划。","我刚看了下课表，还是4周，但每周只能拿出6小时了。帮我把计划改一下。","我负责系统评估。请把 JobNavigator-IT 的团队结果和能确认的个人贡献分开。","@个人分析 请查一下格物 RAG 项目里的检索、重排和评测代码，看看有哪些能在面试时展示的证据。","我想换方向，改做数据分析实习。时间预算沿用刚才的安排。"]
TEXT[2]="4周10小时"
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("--resume")
    parser.add_argument("--start",type=int,default=7)
    parser.add_argument("--end",type=int,default=12)
    parser.add_argument("--archive",required=True)
    args=parser.parse_args()
    out=Path("runs/coop_v4")/args.name
    out.mkdir(parents=True,exist_ok=bool(args.resume))
    raw=out/"rooms"
    old=json.loads((Path("runs/rooms")/(args.archive+".json")).read_text("utf8"))
    app=server.create_app(archive_dir=raw)
    jid=args.resume
    def log(**row):
        print(row,flush=True)
        with (out/"events.jsonl").open("a",encoding="utf8") as fp:
            fp.write(json.dumps(row,ensure_ascii=False)+"\n")
    def get(suffix=""):
        return app.test_client().get("/api/runs/"+jid+suffix).get_json()
    def send(data,start=False):
        res=app.test_client().post("/api/runs" if start else "/api/runs/"+jid+"/messages",json=data)
        if res.status_code not in (200,202):raise RuntimeError((res.status_code,res.get_json().get("error")))
        return res.get_json()
    def dm(i,role):
        before=get()
        ids=send(dict(type="private",to=[role],text=TEXT[i]))["ids"]
        for _ in range(360):
            note=next(t for t in get("/inbox")["threads"][role] if t["id"] in ids)
            if note["state"]!="生成中":break
            time.sleep(.25)
        after=get()
        log(step=i,dm=role,state=note["state"],unshared=not note["shared"],unchanged=before.get("report")==after.get("report"),
            summary_matches=note["summary"]==TEXT[i],time_parsed="每周10小时" in note["summary"],usage=after["private_costs"][-1:])
        return note
    def split(i):
        t=TEXT[i]
        if not t.startswith("@"):return "",t
        return t[1:].split(" ",1)
    def tag():
        return dict(client_id=uuid.uuid4().hex,input="typed")
    seen=set()
    def after(c,b,t):
        if args.resume or jid is None or first!=jid:return
        intent=t['dispatch']['intent']
        if intent=="profile_overview" and 2 not in seen:
            note=dm(2,L)
            assert "每周10小时" in note["summary"]
            ev=send(dict(type="share",target=L,id=note["id"],text=note["summary"]))
            log(step=2,posted=ev["id"],at=t["turn"])
            seen.add(2)
        i={"profile_overview":3,"compare_roles":4,"check_requirements":4,"verify_premise":5}.get(intent)
        if i and i not in seen:
            name,q=split(i)
            item=send(dict(type="public",target=name,text=q,mention_trace=tag()))
            log(step=i,posted=item["id"],target=name,at=t["turn"])
            seen.add(i)
    def execute(*a,**kw):
        return run(*a,**kw,after_artifact=after)
    server.run=execute
    def wait(step):
        last=0
        for _ in range(1700):
            r=get()
            for t in r["turns"][last:]:
                m=t["metrics"]["actor"]
                print(t["turn"],t["dispatch"]["intent"],m["input"]+m["output"],round(m["seconds"],2),flush=True)
            last=len(r["turns"])
            if r["status"]!="running":break
            time.sleep(.45)
        time.sleep(.35)
        co=r.get("coordination",{})
        rep=r.get("report",{})
        summary=rep.get("council",{})
        log(step=step,id=jid,status=r['status'],gaps=co.get("completion_gaps"),metrics=r.get("metrics"),choice=summary.get("chosen"),
            votes=[(v["role"],v["pick"],v.get("reused",False),v['mode']) for v in summary.get("opinions",[])],
            budget=sum([s["data"].get("budget",{}).get("available",0) for s in rep.get("sections",[]) if s["role"]==L and s["data"].get("budget")]),
            error=(r.get("error") or "")[:145])
        if r["status"] not in ("completed","needs_revision"):raise RuntimeError("run failed")
        return r
    if not args.resume:
        first=jid=send(dict(goal=TEXT[1],start_analysis=True,resources=old["resources"],site_settings=old["site_settings"],max_turns=20),True)["id"]
        wait(1)
    for i in range(args.start,args.end+1):
        target,q=split(i)
        params=dict(parent_id=jid,goal=q,start_analysis=True,mention=target,max_turns=20)
        if target:params["mention_trace"]=tag()
        if i in (7,10):
            note=dm(6 if i==7 else i,P)
            # Approve the exact user-stated information using the editable summary control.
            params["share_origin"]=dict(id=note["id"],role=P)
        jid=send(params,True)["id"]
        wait(i)
if __name__=="__main__":main()
