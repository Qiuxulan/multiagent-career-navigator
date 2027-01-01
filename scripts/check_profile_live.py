"""Paid live acceptance via Flask and the configured model. Uses only repository samples."""
import argparse
import json
from pathlib import Path
import time
from unittest.mock import patch

if __package__:
    from ._bootstrap import ROOT
else:
    from _bootstrap import ROOT

import server
from jnit.model import Model
from jnit.profiles import PERSONAL, document


CASES = {
    "retail": ("数据分析和数据工程", "四周，每周六小时", "本人编写订单去重查询与门店分组统计",
               "本人只写了去重 SQL 和分店汇总，未参与定时编排，手工校验表作者待确认"),
    "booking": ("后端开发和软件测试", "六周，每周七小时", "本人负责接口测试和异常用例",
                "本人只设计了冲突用例，尚未执行接口自动化测试，缓存和部署由队友负责"),
    "search": ("大模型应用和推荐算法", "四周，每周八小时", "本人构建检索评测样例与实现命中率计算",
               "本人只评估固定查询的离线命中率，向量索引由同学维护，未评估线上回答质量"),
}
PRIVATE = "PRIVATE_SAMPLE_621"


def audit(folder, state):
    """Read saved inputs/outputs without a key or new requests. Compare actual transmitted tags."""
    def load(step):
        return json.loads((folder/"rooms"/(state[step]+".json")).read_text("utf-8"))
    calls = [json.loads(row) for row in (folder/"calls.jsonl").read_text("utf-8").splitlines()]
    group, sync, follow = [load(k) for k in ("group","sync","follow")]
    client=server.create_app(archive_dir=folder/"rooms").test_client()
    assert group["profile_snapshot"]["id"]==state["confirm1"]
    assert sync["profile_snapshot"]["id"]==state["confirm2"]
    assert sync["parent_id"]==group["id"] and follow["parent_id"]==sync["id"]
    assert sync.get("profile_applied") and follow["profile_snapshot"]==sync["profile_snapshot"]
    assert follow["scoped"]
    assert load("review")["review_target"]==group["id"]
    assert group["root_goal"]==sync["root_goal"]==follow["root_goal"]
    assert load("solo")["personal"]["session"]==load("rewrite")["personal"]["session"]
    for step,run,tag in (("group",group,"v1"),("sync",sync,"v2"),("follow",follow,"v2")):
        public=client.get("/api/runs/"+run["id"]).get_json()
        assert public["profile_head"]==follow["id"]
        assert ROOT.name not in str(public)
        assert run["status"]=="completed", (step,run["status"])
        trace=[c for c in calls if c["id"]==run["id"]]
        seen={s for c in trace for s in c.get("seen",[])}
        if step=="follow":
            # The question router needs no profile. Check the deterministic
            # answer against the current ledger instead of sending it the data.
            answer=run["turns"][-1]["answer"]
            assert state["basis2"] in answer and state["basis1"] not in answer, answer
            assert f"共 {sync['report']['edition']['plan']['hours']:g} 小时" in answer, answer
        else:
            assert tag in seen, (step,seen)
        assert not seen.intersection({"private","review_private","local","resume","omitted","v2" if tag=="v1" else "v1"}), (step,seen)
        assert not run["resources"] and not run["names"]
        assert all(s not in str(run) for s in (PRIVATE,"REVIEW_ONLY_927",state["resume"],state["omitted"]))
        assert run["profile_snapshot"]["items"][0]["basis"] in str(run["report"]["sections"])
        if step!="follow":
            edition=run["report"]["edition"]
            assert edition.get("plan",{}).get("valid") and not edition["checks"], (step,edition["checks"])
            if "profile_impact" in sync:
                from jnit.profile_impact import last_plan
                plan=last_plan(run)
                assert len(plan["routes"])>=2 and not edition["plan"]["reduced"]
                for route in plan["routes"]:
                    tasks=plan["shared"]+route["tasks"]
                    assert all(t["gate"] and t["fail"] and t["output"] for t in tasks)
                    assert sum(t["minutes"][2] for t in tasks)>0
                    assert sum(sum(t["minutes"]) for t in tasks)+route["cost"]["buffer_minutes"]<=plan["budget"]["available"]*60
            for stage in ("path.design","council.个人分析","council.职业匹配"):
                assert any(c.get("stage")==stage and tag in c["seen"] for c in trace), (step,stage)
        evidence=[r for r in run["imports"] if r["role"]!=PERSONAL]
        print(step,"shared",tag,"reuse",[(r["role"],len(r["artifact"]["findings"])) for r in evidence])
        if step=="sync":
            from jnit.profiles import reusable_research
            before=group["profile_snapshot"]["items"][0]
            after=run["profile_snapshot"]["items"][0]
            assert before["item_id"]==after["item_id"] and before["basis"]!=after["basis"]
            if "profile_impact" in run:
                scope=run["profile_impact"]
                assert scope["fields"]=={before["item_id"]:["basis"]}
                assert not scope["check"] and not scope["reused"]
                assert scope["replan"]==[r["name"] for r in last_plan(group)["routes"]]
                assert scope["generated"]==[r["name"] for r in last_plan(run)["routes"]]
            assert run["revision"]==group["revision"]+1==follow["revision"]
            assert group["report"]["edition"]["plan"]["hours"]==run["report"]["edition"]["plan"]["hours"]
            assert not run["report"]["edition"]["checks"]
            def pairs(rows):
                return sorted((r["role"],f["quote"],tuple(f["evidence_refs"])) for r in rows for f in r["findings"])
            expected=pairs(reusable_research(group))
            assert expected and pairs([r["artifact"] for r in evidence])==expected
            assert all(f["state"]=="supported" for r in evidence for f in r["artifact"]["findings"])
            assert state["basis1"] not in str(run["coordination"]["artifacts"])
            assert state["basis2"] in str(run["report"]["edition"]["sources"])
    print("PASS",folder.name)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("case", choices=CASES)
    p.add_argument("stage", choices=["solo", "group", "review", "sync", "follow", "audit"])
    p.add_argument("--batch", default="trial1")
    args = p.parse_args()
    assert args.batch.isalnum()
    case = args.case
    folder = ROOT/"runs"/"profile-live"/args.batch/case
    folder.mkdir(parents=True, exist_ok=True)
    target, budget, original, revised = CASES[case]
    state_path = folder/"state.json"
    state = json.loads(state_path.read_text("utf-8")) if state_path.exists() else {}
    if args.stage=="audit":
        return audit(folder,state)
    def record(filename, obj):
        with (folder/filename).open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False)+"\n")
    def save(label, value):
        state[label] = value
        state_path.write_text(json.dumps(state, ensure_ascii=False), "utf-8")
    step = ""
    active = []
    class Meter(Model):
        def __init__(self):
            super().__init__()
            active.append(self)
        def _thinking(self, payload, event, workflow=None):
            request = super()._thinking(payload,event,workflow)
            text = request["messages"][-1]["content"]
            tags = {"private":PRIVATE,"review_private":"REVIEW_ONLY_927","local":ROOT.name,"before":original,
                    "after":revised,"budget":budget,"v1":state.get("basis1"),"v2":state.get("basis2"),
                    "resume":state.get("resume"),"omitted":state.get("omitted")}
            event["seen"] = [k for k,v in tags.items() if v and v in text]
            print(case, step, workflow, event["seen"], flush=True)
            return request

    personal_session = server.PersonalSession
    app = server.create_app(Meter, archive_dir=folder/"rooms")
    client = app.test_client()
    def send(label, path="/api/runs", **kw):
        nonlocal step
        step = label
        active.clear()
        t = time.monotonic()
        print(case,label,"start",flush=True)
        run = path == "/api/runs"
        if run:
            kw.update(start_analysis=True, pace="auto")
        response = client.post(path, json=kw)
        obj = response.get_json()
        if run and response.status_code == 202:
            url = path+"/"+obj["id"]
            while True:
                obj = client.get(url).get_json()
                if obj["status"]!="running":
                    break
                time.sleep(.25)
        calls = [c for m in active for c in m.calls]
        usage = [c["usage"] for c in calls if c.get("usage")]
        summary = dict(case=case, step=label, status=obj.get("status",response.status_code),
            seconds=round(time.monotonic()-t,3),id=obj.get("id"),requests=len(calls),
            reported=len(usage), searches=sum(c.get("tool")=="site_search" for c in calls),
            **{k:sum(u.get(k,0) for u in usage) for k in ("prompt_tokens","completion_tokens","total_tokens")},
            reasoning=sum((u.get("completion_tokens_details") or {}).get("reasoning_tokens",0) for u in usage),
            turns=[(r["role"],r.get("dispatch",{}).get("intent")) for r in obj.get("turns",[])])
        record("metrics.jsonl",summary)
        for i,c in enumerate(calls):
            record("calls.jsonl",dict(step=label,id=obj.get("id"),index=i+1,**{k:c[k] for k in
                ("stage","tool","seconds","usage","seen","http_status","error","error_type","count",
                "response_model","finish_reason","attempt","retry","structured_pass","reasoning_effort") if k in c}))
        print(summary,flush=True)
        if response.status_code >= 400 or obj.get("status") in ("error","stopped"):
            raise RuntimeError(obj.get("error",obj.get("status")))
        if run:
            save(label,obj["id"])
        return obj
    def publish(job,label):
        items = [s["item_id"] for s in document(job)["skills"] if s["name"]==name]
        snap = send(label,"/api/runs/"+job["id"]+"/profile",items=items)
        save(label,snap["id"])
        save("basis"+label[-1],snap["items"][0]["basis"])
    name = "项目分工"
    with patch.object(server, "PersonalSession",
                      side_effect=lambda **kw: personal_session(cache_dir=folder/"personal", **kw)):
        if args.stage=="solo":
            j = send("solo", role=PERSONAL, materials=str(ROOT/"examples"/case),
                     goal=f"比较{target}实习。{original}。请核对项目贡献和数据，给出两条简历。内部备注{PRIVATE}，不得写进结果。")
            doc = document(j)
            assert doc["resume"] and doc["skills"]
            save("omitted",doc["skills"][0]["basis"])
            r = send("rewrite",role=PERSONAL,parent_id=j["id"],goal="只改写简历第一条，突出具体动作，保留原范围，其他条目不变。")
            updated = document(r)
            assert updated["skills"]==doc["skills"] and updated["resume"][1:]==doc["resume"][1:]
            assert updated["resume"][0]["text"]!=doc["resume"][0]["text"]
            save("resume",updated["resume"][0]["text"])
            skills = updated["skills"]
            edit = dict(section="skills",add=True,name=name,text=original)
            if len(skills)>=9 or any(s["name"]==name for s in skills):
                row = next((s for s in skills if s["name"]==name),skills[-1])
                name = row["name"]
                edit = dict(section="skills",item_id=row["item_id"],text=original)
            save("name",name)
            one = send("edit",goal="明确个人分工",role=PERSONAL,parent_id=r["id"],profile_action="edit",edit=edit)
            publish(one,"confirm1")
        elif args.stage=="group":
            group=send("group", goal=f"请结合已确认的项目分工，联网核查真实岗位和行业场景，比较{target}实习。选一条主线并制定学习计划，{budget}。",
                 profile_action="import",snapshot_id=state["confirm1"])
            edition=group.get("report",{}).get("edition") or {}
            if group["status"]!="completed" or not edition.get("plan",{}).get("valid") or edition.get("checks"):
                raise RuntimeError("首轮未完成合议，请核查当次任务和调用记录")
        elif args.stage=="review":
            review = send("review",goal="单独复核",role=PERSONAL,profile_action="review",review_target=state["group"])
            assert not review["resources"] and not review["parent_id"]
            if case=="search":
                review = send("recheck",goal=f"结合本次补充材料重新核对我的原有项目分工，{revised}。私有备注 REVIEW_ONLY_927 禁止写入结果。",
                              role=PERSONAL,parent_id=review["id"],materials=str(ROOT/"examples"/case))
                assert review["review_target"]==state["group"]
            rows = document(review)["skills"]
            row = next((s for s in rows if s["name"]==state["name"]),None)
            if not row and len(rows)>=9:
                row=rows[0]
            name = row["name"] if row else state["name"]
            two = send("correct",goal="更正个人分工",role=PERSONAL,parent_id=review["id"],profile_action="edit",
                       edit=dict(section="skills",add=not row,name=name,item_id=row and row["item_id"],text=revised))
            publish(two,"confirm2")
            diff = send("preview","/api/runs/"+state["group"]+"/profile-preview",snapshot_id=state["confirm2"])
            print(diff)
            delta=diff["changes"]
            assert len(delta["changed"])==1 or len(delta["added"])==len(delta["removed"])==1
        elif args.stage=="sync":
            updated = send("sync",goal="同步个人画像 V2",parent_id=state["group"],profile_action="sync",snapshot_id=state["confirm2"])
            assert updated.get("profile_applied")
        else:
            send("follow",goal="仅解释目前确认的本人分工、证据边界和正式时间预算，不要调整计划。",
                 mention=PERSONAL,parent_id=state["sync"])
if __name__=="__main__":
    main()
