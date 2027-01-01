"""Repeat a previous personal-material question as a fresh group. Uses paid API."""
if __package__:
    from ._bootstrap import ROOT
else:
    from _bootstrap import ROOT
import argparse
import json
from datetime import datetime
from pathlib import Path

from jnit.model import Model
from jnit.dialog import Room
from jnit.scheduler import run


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path,help="上次网页导出或 runs/personal 下的会话文件")
    p.add_argument("--output",type=Path,default=Path("runs")/datetime.now().strftime("team-%Y%m%d-%H%M%S"))
    args=p.parse_args()
    src=json.loads(args.source.read_text(encoding="utf-8-sig"))
    goal=src.get("goal") or src["material_context"]
    resources=src["resources"]
    if not goal or not resources:
        p.error("没有原始目标或材料")
    out=args.output
    out.mkdir(parents=True,exist_ok=False)
    m=Model()
    m.site_settings=src.get("site_settings",{})
    def report(event):
        print(json.dumps(event,ensure_ascii=False),flush=True)
        with (out/"progress.jsonl").open("a",encoding="utf8") as f:
            f.write(json.dumps(event,ensure_ascii=False)+"\n")
    def done(t):
        a=t["artifact"]
        report(dict(turn=t["turn"],role=t["role"],action=a["intent"],status=a["status"],
                    next=t.get("next_role"),**t["metrics"]["actor"]))
        (out/f"turn-{t['turn']:02d}.json").write_text(json.dumps(t,ensure_ascii=False),encoding="utf8")
    report(dict(start=datetime.now().astimezone().isoformat(),model=m.name,materials=len(resources)))
    box=Room(goal)
    box.pace="auto"
    result=run(m,goal,resources=resources,names=src.get("names",""),on_turn=done,on_recovery=report,inbox=box,
               policy="quality",strategy="dynamic")
    result.update(box.view())
    result["model"]=m.name
    (out/"group.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
    report(dict(status=result["status"],gaps=result["coordination"]["completion_gaps"],**result["metrics"]))
    return int(result["status"]=="error")


if __name__=="__main__":
    raise SystemExit(main())
