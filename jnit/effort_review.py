"""Review unusually coarse estimates without changing the user's available hours."""
from copy import deepcopy
from .model import ServiceUnavailable


def review_estimates(model, plan, goal):
    from .learning import passed, reprice
    from .context_budget import workflow_ask
    if not getattr(model,"delivery_enabled",False):return
    budget=plan["budget"]
    locked=passed(plan)
    rows=[t for t in plan["shared"]+[t for r in plan["routes"] for t in r["tasks"]] if t["id"] not in locked]
    # A long task triggers an estimate review, never an automatic cap or a linear discount.
    outliers=[t for t in rows if sum(t["minutes"])>max(40,budget["weekly"]*4)*60]
    if not outliers:return
    packet=dict(目标=goal[:600],预算=budget,
                项目=[r["project"][:140] for r in plan["routes"]],
                待复核=[{k:t.get(k) for k in ("id","name","minutes","basis","output","gate")} for t in outliers])
    prompt="""复核长任务是否误把学期容量当作实际工作量。按可检验的操作数、数据规模和每项耗时重估。保持原任务交付范围和测试；不按比例折扣。时间合理也请给出计算依据。不要把远期发展混入当前作品。只返回 JSON
{"answer":"估算结论","estimates":[{"id":"待复核中的原编号","minutes":[学习分钟,开发分钟,测试分钟,文档分钟],"basis":"数量和单次用时的具体依据"}]}。"""
    try:
        reply=workflow_ask(model,"path.review",prompt,packet,packet)
        proposals=reply.get("estimates",[])
        if not isinstance(proposals,list):proposals=[]
        copy=deepcopy(plan)
        by_id={t["id"]:t for t in copy["shared"]+[t for r in copy["routes"] for t in r["tasks"]]}
        pending=[]
        reasons=[]
        for task in outliers:
            matches=[p for p in proposals if isinstance(p,dict) and p.get("id")==task["id"]]
            p=matches[0] if len(matches)==1 else {}
            mins=p.get("minutes")
            reason=p.get("basis")
            if not (isinstance(reason,str) and reason.strip() and isinstance(mins,list) and len(mins)==4
                    and all(type(n)==int and 0<=n<=18000 for n in mins) and sum(mins)>0
                    and all(m or not prev for m,prev in zip(mins,task["minutes"]))):
                pending.append(task["name"])
                continue
            by_id[task["id"]].update(minutes=mins,basis=reason.strip()[:160])
            reasons.append(dict(id=task["id"],before=task["minutes"],after=mins,reason=reason.strip()[:160]))
        updated=reprice(copy,budget)
        plan.update(shared=updated["shared"],routes=updated["routes"],estimate_review=reasons)
    except (ServiceUnavailable,RuntimeError,ValueError,AttributeError,TypeError,KeyError):
        pending=[t["name"] for t in outliers]
    if plan.pop("estimate_pending",None):
        plan["changes"]=[x for x in plan.get("changes",[]) if not x.startswith("长任务工时仍为初估")]
    if pending:
        plan["estimate_pending"]=pending
        plan.setdefault("changes",[]).append("长任务工时仍为初估，需先用小样本测量："+ "、".join(pending))
