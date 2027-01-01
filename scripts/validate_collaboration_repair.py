"""Run the user's existing real planning goal without adding project names or user replies."""
if __package__:
    from ._bootstrap import ROOT
else:
    from _bootstrap import ROOT
import json,time,sys
from pathlib import Path
from datetime import datetime
from jnit.model import Model
from jnit.scheduler import run
r=json.loads((Path("runs/rooms")/(sys.argv[1]+".json")).read_text(encoding="utf-8"))
folder=Path("runs")/("collaboration-repair-"+datetime.now().strftime("%Y%m%d-%H%M%S"));folder.mkdir(parents=True)
m=Model();start=time.perf_counter()
print(folder,flush=True)
def on_start(role,task):print("START",role,task[:110],flush=True)
def on_turn(turn):
 (folder/"latest.json").write_text(json.dumps(turn,ensure_ascii=False,indent=2),encoding="utf-8")
 print("TURN",turn["turn"],turn.get("speaker",turn["role"]),turn.get("dispatch",{}).get("intent"),flush=True)
result=run(m,r["goal"],strategy="dynamic",max_turns=20,token_limit=300000,
           resources=r["resources"],names=r.get("names",""),on_start=on_start,on_turn=on_turn)
result["calls"]=m.calls;result["elapsed"]=round(time.perf_counter()-start,2)
(folder/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
print("DONE",result["status"],len(result["turns"]),result.get("metrics"),flush=True)
