"""Run public, material-free collaboration checks and retain actual dispatch traces."""
if __package__:
    from ._bootstrap import ROOT
else:
    from _bootstrap import ROOT
import json,time
from datetime import datetime
from pathlib import Path
from jnit.model import Model
from jnit.scheduler import run


def main():
    folder=Path("runs")/("problem-dispatch-"+datetime.now().strftime("%Y%m%d-%H%M%S"))
    folder.mkdir(parents=True,exist_ok=True)
    goals=["行业前景分析：AI编程对后端开发的哪些任务影响较大，哪些任务更依赖人工判断？区分观点与证据，这次只回答行业问题，不需要个人画像、岗位投递建议或学习计划。",
           "岗位职责对比：比较后端开发与数据工程的主要职责，再请学习规划提前比较两方向共享的先修与长期学习投入。缺少个人资料时明确保留个体差异，不需要完整课程表，也无需向用户追问。"]
    print(folder,flush=True)
    for i,goal in enumerate(goals,1):
        m=Model();start=time.perf_counter()
        def on_start(role,task):print(i,"START",role,task[:130],flush=True)
        def on_turn(t):
            (folder/f"case-{i}-latest.json").write_text(json.dumps(t,ensure_ascii=False,indent=2),encoding="utf-8")
            print(i,"TURN",t.get("turn"),t.get("role"),t.get("dispatch",{}).get("intent"),t.get("artifact",{}).get("status"),flush=True)
        result=run(m,goal,strategy="dynamic",max_turns=10,on_start=on_start,on_turn=on_turn,token_limit=120000)
        result["elapsed"]=round(time.perf_counter()-start,2)
        result["calls"]=m.calls
        (folder/f"case-{i}.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        print(i,"DONE",result["status"],result["elapsed"],len(result["turns"]),result.get("metrics"),flush=True)
if __name__=="__main__":main()
