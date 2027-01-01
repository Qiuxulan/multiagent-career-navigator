"""Continue an actual material-free check from its retained evidence, without re-searching."""
if __package__:
    from ._bootstrap import ROOT
else:
    from _bootstrap import ROOT
import sys,json
from pathlib import Path
from jnit.scheduler import run
from jnit.model import Model
from jnit.dialog import Room
p=Path(sys.argv[1]);old=json.loads(p.read_text(encoding="utf-8"))
m=Model();box=Room(old["goal"]);box.pace="auto"
def turn(t):print("TURN",t.get("turn"),t.get("role"),t.get("dispatch",{}).get("intent"),flush=True)
r=run(m,old["goal"],strategy="dynamic",max_turns=5,prior=old["turns"],prior_evidence=old["coordination"]["evidence"],prior_tasks=old["coordination"]["tasks"],inbox=box,on_turn=turn)
r["calls"]=m.calls
p.with_name(p.stem+"-continued.json").write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding="utf-8")
print(r["status"],r["coordination"].get("completion_gaps"),flush=True)
