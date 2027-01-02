"""Continue a real run from its saved evidence and remaining task budget."""
if __package__:
    from ._bootstrap import ROOT
else:
    from _bootstrap import ROOT
import argparse,json
from pathlib import Path
from jnit.scheduler import run
from jnit.model import Model
from jnit.dialog import Room
from jnit.personal import PersonalSession
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("result",type=Path)
parser.add_argument("--token-limit",type=int,default=None,help="Optional cumulative token limit; no limit by default")
parser.add_argument("--max-total-turns",type=int,default=20)
args=parser.parse_args()
p=args.result;old=json.loads(p.read_text(encoding="utf-8"))
m=Model();box=Room(old["goal"]);box.pace="auto"
def turn(t):print("TURN",t.get("turn"),t.get("role"),t.get("dispatch",{}).get("intent"),flush=True)
session=PersonalSession(state=old.get("personal"),resources=old.get("personal",{}).get("resources",[]))
previous=old.get("prior_turns",[])+old["turns"]
remaining=args.max_total_turns-max((t["turn"] for t in previous),default=0)
if remaining<=0:raise SystemExit("No remaining turns in validation budget")
r=run(m,old["goal"],strategy="dynamic",max_turns=remaining,token_limit=args.token_limit,personal=session,prior=previous,prior_evidence=old["coordination"]["evidence"],prior_tasks=old["coordination"]["tasks"],inbox=box,on_turn=turn)
r["prior_turns"]=previous
r["calls"]=m.calls
p.with_name(p.stem+"-continued.json").write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding="utf-8")
print(r["status"],r["coordination"].get("completion_gaps"),flush=True)
