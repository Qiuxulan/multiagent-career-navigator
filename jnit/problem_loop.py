"""Review unanswered user questions only when the executable request queue is empty."""
from .coordinator import Coordinator
from .dispatch_rules import SCENARIOS
from .publication import FINAL
from .goal_loop import current
from .context_budget import workflow_ask
from .capabilities import live


def review_goal(c,model):
    _,final=current(c)
    if not c.artifacts:return
    if final and not c.dirty:
        c.goal_review=dict(ready=True,reason="沿用尚未受新信息影响的有效结论",gaps=[])
        return
    if c.graph.pending() or any(t["status"] in ("running","pending","retry_wait","failed","blocked") for t in c.tasks.values()):return
    signature=tuple((a["id"],a.get("status")) for a in c.artifacts)
    if signature==getattr(c,"review_signature",None):return
    c.review_signature=signature
    arts=[]
    for a in c.artifacts:
        if a["intent"] in FINAL or a.get("branch"):continue
        arts.append(dict(id=a["id"],role=a["role"],task=a["intent"],
            findings=[dict(id=f["id"],text=f["statement"],state=f.get("state"))
                      for f in a.get("findings",[]) if live(c.graph,f["id"])],
            unresolved=a.get("unresolved",[])[:3]))
    data=dict(goal=c.goal,conditions=c.context,results=arts[-10:],
        completed=[dict(intent=t["intent"],question=t["question"],status=t["status"])
                   for t in c.tasks.values()][-12:],
        actions={k:dict(role=v[0],when=v[1]) for k,v in SCENARIOS.items() if k not in FINAL})
    prompt="""检查用户真正要求的问题是否已经回答。角色齐全、产物齐全和轮数不是完成条件。
只为尚未回答且会改变结论的具体问题提任务。学习规划可提前比较投入、验证先修或反馈可行性，无需等待职业与行业报告齐全。
仅要求画像或行业分析时不扩展成岗位与学习全流程。用户明确要求路径时必须处理路径，不得因已有岗位资料就结束。
先看已有判断及边界，普通未知可明确保留，不要求人工补齐。已经查过而无新增依据的问题不要改写后重查。与目标无关的缺口不派单。
返回 JSON {"ready":true,"reason":"为何可以汇总或缺少什么","gaps":["尚未回答的关键问题"],"tasks":[{"intent":"允许动作","question":"具体问题","reason":"会改变哪个决定","trigger":"blocking_gap","basis_refs":["USER_GOAL或结果中的真实编号"]}]}。
最多两项任务。没有关键缺口则ready为true、tasks为空。证据不足也可给出有边界的结论，但不能掩盖用户明确要求且尚未执行的工作。"""
    try:
        value=workflow_ask(model,"dispatch.frontier",prompt,data,data)
        if not isinstance(value,dict):raise ValueError("完成核查格式错误")
    except (ValueError,RuntimeError,AttributeError,TypeError,KeyError) as exc:
        c.goal_review=dict(ready=False,gaps=["本轮目标完成核查未成功，保留已有成果"],error=type(exc).__name__)
        c.goal_reviews=getattr(c,"goal_reviews",[])+[dict(c.goal_review,artifacts=list(signature))]
        return
    added=[]
    for proposal in value.get("tasks",[])[:2] if isinstance(value.get("tasks"),list) else []:
        if not isinstance(proposal,dict) or proposal.get("intent") in FINAL:continue
        proposal=dict(proposal)
        proposal.setdefault("trigger","blocking_gap")
        task=Coordinator.add(c,proposal,"问题缺口")
        if task:added.append(task["id"])
    c.goal_review=dict(ready=value.get("ready") is True and not value.get("tasks") and not added,
        reason=str(value.get("reason",""))[:400],gaps=[str(x)[:240] for x in value.get("gaps",[])[:4]]
        if isinstance(value.get("gaps"),list) else [],tasks=added)
    c.goal_reviews=getattr(c,"goal_reviews",[])+[dict(c.goal_review,artifacts=[a["id"] for a in c.artifacts])]
    if c.goal_review["ready"]:
        refs=[a["id"] for a in c.artifacts if a["intent"] not in FINAL and any(live(c.graph,f["id"]) for f in a.get("findings",[]))]
        task=Coordinator.add(c,dict(intent="finalize_recommendation",question=c.goal,
            reason=c.goal_review["reason"] or "关键问题已处理，汇总已有证据与边界",trigger="finalization",
            basis_refs=refs[-10:] or ["USER_GOAL"]),"问题完成核查")
        if task:task["problem_driven"]=True
