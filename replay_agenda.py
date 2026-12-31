"""Offline controller test. Use cached business outputs and explicit rule-based peer stubs.
There is no model reasoning or quality comparison in these nine checks."""
from unittest.mock import patch
import re
from benchmark_agenda import ROOT,read,write,POLICIES,CASES
from jnit.agents import Reply
from jnit.dialog import Room
from jnit.proof import P,J,I,L
from jnit.learning import learning
from jnit.scheduler import run
from jnit.agenda import JOBS,INDUSTRY

class Stub:
    def __init__(self):
        self.calls=[]
        self.data=read(ROOT/"freeze.json")
        self.page_cache={x['fingerprint']:x['text'] for ps in self.data.values() for x in ps}

    def ask(self,system,data):
        if "待审" in data:
            challenges=[]
            for row in data["待审"]:
                if re.search("所有|一律|全部",row["statement"]) and any("本科及以上" in p["text"] for p in row["raw"]):
                    challenges.append(dict(target=row["id"],reason="存在本科及以上的同类反例",impact="不能按统一学历筛除"))
            return dict(challenges=challenges)
        if "同一对象原文" in data:
            for p in data["同一对象原文"]:
                if "本科及以上" in p["text"] and '所有' in data['原判断']:
                    quote=next(m.group() for m in re.finditer(r"\d{4}届本科及以上[^；。]{4,60}",p['text']))
                    return dict(decision="修订",statement=p["title"]+"接受"+quote+"，不能统一排除本科。",reason="反例限定范围。",source=p["id"],quote=quote)
            return dict(decision="待核")
        if "依据" in data and "产物" in data:
            active=[v["id"] for v in data["依据"] if v.get("product")=="L03" and v.get("state")!="superseded"]
            return dict(answer="依据更新的预算复核",findings=[dict(statement="使用最新路线工时",refs=active)])
        if "本次预算" in data:return dict(answer="按预算重排",changes=[])
        return dict(index=0,reason="离线同分按进入队列的顺序",answer="按已核查依据保留。",findings=[],changes=[])

    def save(self):return {}

def cached(n):
    t=read(ROOT/"S1C"/f"t{n}.json")["turn"]
    a=t["artifact"]
    a["status"]="done"
    a.pop("peer_review",None)
    for f in a["findings"]:
        if f.pop("quarantined",False):f["state"]="supported"
    return Reply(t["answer"],artifact=a,personal=t.get("personal") or {},dispatch_proposals=t["dispatch_proposals"] if n in [1,3] else [])

def actor(model,role,task,history,personal=None,dispatch=None):
    op=dispatch["intent"]
    if role==P:return cached(1 if op=='profile_overview' else 5)
    if op in JOBS:return cached(3)
    if op in INDUSTRY:return cached(2)
    artifacts=history["协作状态"]["artifacts"]
    chosen=[a for a in artifacts if a.get("learning")]
    if role==L and op!="audit_plan":
        if chosen:return learning(model,task,history,dispatch)
        reply=cached(8)
        for f in reply.artifact['findings']:
            if f.get("product")!='L05':f['evidence_refs']=['A1F1','A1F2']
        return reply
    refs=['A1F1','A1F2']
    if chosen:refs.extend([f['id'] for f in chosen[-1]['findings'] if f.get('product')=='L03'])
    for a in artifacts:
        if a.get("verdict")=="修订":refs.append(a['findings'][0]['id'])
    # This stub verifies dependency handling only; no recommendation is scored.
    return Reply("离线引用复核",artifact=dict(status="done",findings=[dict(statement="离线核对当前有效引用",state="assumed",evidence_refs=refs)]))

def play(case,group):
    goal=read(ROOT/'pre.json')['goal']
    box=Room(goal);model=Stub()
    events=[]
    def after(c,box,t):
        if events:return
        a=t["artifact"]
        if case=="S2" and a.get("learning"):
            ctx=box.context()
            msg=box.private_note(L,"我只有6周，每周5小时，青桐蓝雨。")
            box.answer_note(Stub,L,msg)
            assert ctx==box.context()
            box.submit(msg["summary"],source="私聊摘要")
            events.append(t["turn"])
        elif case=="S3" and a["role"]==J and a.get("sources"):
            c.graph.observe(c,dict(statement="所有搜推实习都要求硕士。",owner=J,sources=model.data["X"]))
            events.append(t["turn"])
    with patch("jnit.scheduler.invoke",actor):
        r=run(model,goal,inbox=box,personal=model,policy=POLICIES[group],after_artifact=after)
    ev=r["coordination"]["evidence"]
    issues=ev["issues"]
    plans=[a['learning'] for a in r['coordination']['artifacts'] if a.get('learning')]
    limits=[v["budget"]["available"] for v in plans]
    rows=[dict(turn=t['turn'],role=t['role'],action=t['dispatch']['intent'],elapsed=t['metrics']['actor']['seconds']+t['metrics']['dispatch']['seconds'],
               before=t['dispatch']['origin'],after=t['next_role'],proof=t['evidence_delta']) for t in r["turns"]]
    s3=next((i for i in issues if i['target']=='O1'),{})
    passed=r["status"]=="completed" and not any(i["status"]=="open" for i in issues)
    if case=="S3":passed=passed and s3.get("decision")=="修订" and '本科及以上' in s3['quote'] and ev["nodes"]["O1"]['state']=='withdrawn'
    if case=="S2":passed=passed and limits[0]==48 and limits[-1]==30 and "青桐蓝雨" not in str(r)
    result=dict(trial=case+group,status=r["status"],passed=passed,events=events,issues=issues,limits=limits,
                gaps=r["coordination"]["completion_gaps"],rows=rows,seconds=r["metrics"]["seconds"])
    print(case+group,r["status"],passed,len(rows),limits,(s3.get("opened_at"),s3.get("closed_at")),result["gaps"])
    return result

if __name__=="__main__":
    write(ROOT/'offline.json',[play(s,g) for s in CASES for g in POLICIES])
