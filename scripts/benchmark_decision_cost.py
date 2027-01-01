"""Paired DeepSeek input ablation. Hold role prompt, reference menu and model fixed."""
if __package__:
    from ._bootstrap import ROOT
else:
    from _bootstrap import ROOT
import json, time, argparse
from pathlib import Path
from jnit.context_budget import evidence, artifact_summaries
from jnit.cooperation import Collaboration
from jnit.decision import advise
from jnit.live import seed
from jnit.capabilities import resume_board
from jnit.scheduler import metrics
from jnit.model import Model
from jnit.learning import snapshot
from jnit.proof import P,J,L,I

def history(r):
    pre=r["turns"][:-1]
    c=Collaboration(r["goal"])
    seed(c,pre)
    resume_board(c,pre,r["coordination"]["evidence"])
    h=dict(用户目标=r["goal"],补充条件="\n".join(e["text"]for e in r["feedback"] if e["kind"]!="question"),
        协作状态=c.view(),已有发言=[])
    d=r["turns"][-1]["dispatch"]
    return c,h,d

def pair(source,target):
    r=json.loads(Path(source).read_text("utf-8"))
    c,h,d=history(r)
    rows=[]
    for i,variant in enumerate(("compact","expanded","expanded","compact"),1):
        class InputStudy(Model):
            def ask_bounded(self,stage,system,data,smaller):
                self.base=data
                if variant=="expanded":
                    plan=next(a["learning"] for a in reversed(c.artifacts) if "learning" in a)
                    extra=dict(仅供背景勿引用新编号=dict(上游依据=evidence(h,d,6200),
                          历轮摘要=artifact_summaries(c.artifacts,3700),排期=snapshot(plan),能力表=h["协作状态"]["capabilities"]))
                    data=dict(data,**extra)
                return super().ask_bounded(stage,system,data,smaller)
        m=InputStudy()
        start=time.perf_counter()
        a=advise(m,h,d).artifact
        stats=metrics(m.calls,time.perf_counter()-start)
        ids={k for x in a["findings"] for k in x["evidence_refs"]}
        personal=[a for a in c.artifacts if a["role"]==P]
        used=any(x["id"] in ids for art in personal for x in art["findings"])
        owners={c.graph.nodes[k].get("role") for k in ids}
        choice=a.get("route_pick")
        plan=next(a["learning"] for a in reversed(c.artifacts) if a.get("learning",{}).get("routes"))
        flags=dict(全有引用=all(x["evidence_refs"]for x in a["findings"]),分工=used,
                   四方引用={P,J,L,I}<=owners,选择=type(choice) is int and choice in range(len(plan["routes"])),
                   有下一步=any(f.get("dimension")=="action" for f in a["findings"]),
                   多方向=len(plan["routes"])>1)
        rows.append(dict(index=i,mode=variant,metrics=stats,check=flags,artifact=a,calls=m.calls))
        print(i,variant,stats["input"]+stats["output"],round(stats["seconds"],2),flags,flush=True)
        target.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf-8")
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    parser.add_argument("target",type=Path)
    args=parser.parse_args()
    pair(args.source,args.target)
