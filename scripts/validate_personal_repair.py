"""Inspect or run a real authorized personal-material configuration from a local history."""
if __package__:
    from ._bootstrap import ROOT
else:
    from _bootstrap import ROOT
import argparse,json,time
from datetime import datetime
from pathlib import Path
from jnit.personal import PersonalSession
from jnit.personal.retrieval import first_pass
from jnit.model import Model
from jnit.scheduler import run

parser=argparse.ArgumentParser()
parser.add_argument("source_run")
parser.add_argument("--run",action="store_true")
args=parser.parse_args()
source=json.loads((Path("runs/rooms")/(args.source_run+".json")).read_text(encoding="utf-8"))
folder=Path("runs")/("personal-repair-"+datetime.now().strftime("%Y%m%d-%H%M%S"));folder.mkdir(parents=True)
session=PersonalSession(resources=source["resources"],names=source.get("names",""))
print(folder,flush=True)
if not args.run:
 session.prepare();opened=session.index.expand(["个人资料概览"],overview=True)
 trace={};pages=first_pass(session.index,["个人资料概览"],session.limits,session.names,True,"R3",trace)
 report=dict(opened=opened,coverage=trace,stats=session.index.stats,
             sources=[dict(path=p.get("display_path"),chars=len(p["text"])) for p in pages])
 print(json.dumps(report,ensure_ascii=False),flush=True)
else:
 model=Model();original=model.ask_personal
 def ask(stage,prompt,data):
  start=time.perf_counter();out=original(stage,prompt,data)
  print("STAGE",stage,round(time.perf_counter()-start,2),flush=True)
  return out
 model.ask_personal=ask
 goal="请根据已添加资料建立有广度的个人画像，覆盖课程知识、论文科研、不同项目和个人背景，主要判断附材料依据。先不限定职业方向，不调用其他顾问。"
 report=run(model,goal,role="个人分析",personal=session)
 report["calls"]=model.calls
 for t in report["turns"]:
  print("CLAIMS",len(t.get("personal",{}).get("claims",[])),"SKILLS",len(t.get("artifact",{}).get("independent",{}).get("skills",[])),flush=True)
 print(report["status"],report.get("metrics"),flush=True)
(folder/"result.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
