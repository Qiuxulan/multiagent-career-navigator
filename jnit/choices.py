"""Resolve a user's decision against published alternatives, without inferring consent."""
import re

from .plan_ledger import direction
from .route_delta import commitment
from .study_time import number

POSITION = re.compile(r"第\s*(\d+|[一二两三四五六七八九十]+)\s*(?=\s*(?:个(?!星期|月|小时|学期|周)|条|项|名|位|种|职业方向|方向|学习路线|路线|岗位|方案|选项|职业|$))")
DECIDE = re.compile(r"^(?:我|现在|本期|本次|这次|目前|已经|最终|接下来|决定|确定|确认|就|想|希望|打算|先|还是|请|优先|接着|改成|改为|要|帮我){0,12}"
                    r"(?:只准备|只做|只考虑|主攻|选定|改做|转做|转向|专注于|改为|只投|只选|改选|改成|定为|走|选择|选|按(?:照)?|尝试|试试|选择|换成|换到|做)")
VETO = re.compile(r"先不改|只问|只想了解|先问问|暂不|不要改|不用改|不改(?:动)?(?:原|主|现有)|还没决定|只作比较|试算|先别改|尚未决定|没确定|不确定|[“「].*?[”」]")
CONDITIONAL = re.compile(r"如果|假如|要是|假设|倘若|之前|过去|曾经|别人说|同学说|你说|为什么|能不能|是否|还是选|合适吗|可以吗|怎么样|[吗呢]$")


def alias(name):
    return re.split(r"[（(]",name,maxsplit=1)[0].strip()


def decisions(text):
    """Hypotheses elsewhere in a message must not veto an earlier independent choice."""
    if VETO.search(text):return []
    result=[]
    for sentence in re.split(r"[。；;！!\n？?]",text):
        if re.match(r"^\s*(如果|假设|假如|要是|倘若|之前我|他(?:说|决定)|你说|同学说)",sentence):continue
        for part in re.split(r"[，,]",sentence):
            part=part.strip()
            if CONDITIONAL.search(part):continue
            m=DECIDE.match(part)
            if m:result.append(part[m.end():].strip())
    return result


def alternatives(text,plan,order,route):
    """Return either an exact execution target or a concrete clarification."""
    if route.get("simulation") or re.search("还是选|或者选|还是改|哪个更",text):return {}
    if VETO.search(text):return {}
    existing=commitment(text,plan)
    if existing is not None:return dict(index=existing)
    parts=decisions(text)
    model=route.get("model_candidate") or {}
    focus=model.get("focus","") if model.get("kind")=="direction" else ""
    if not parts:return {}
    names=[direction(r) for r in (plan or {}).get("routes",[])]
    jobs=order or []
    found={}
    unclear=False
    for part in parts:
        if re.search("还是|或者|相比|和.*比较|与.*比较",part):continue
        ordinal=POSITION.search(part)
        if ordinal:
            n=int(number(ordinal[1]))-1
            career=bool(re.search("职业|岗位|职位|推荐排序",part))
            study=bool(re.search("学习|实践|路线|方案|训练",part))
            if not study and 0<=n<len(jobs):found[jobs[n]]=("职业",None)
            if not career and 0<=n<len(names):found[names[n]]=("学习",n)
            unclear=not found
            continue
        for label,values in [("职业",jobs),("学习",names)]:
            for idx,name in enumerate(values):
                base=alias(name)
                if not base or len(base)<2:continue
                tail=re.sub(r"^(?:职业方向|岗位|学习路线|学习方案|方向|路线)[为是：: ]*","",part)
                match=re.match(re.escape(name)+"|"+re.escape(base),tail,re.I)
                if not match or len(tail)>150 or not re.fullmatch(r"(?:这个|这条|相关|方向|路线|为主|岗位|岗|了|吧|先|实际|尝试|试一试|试试|看看|一[下次]|来|重新|准备|做|规划|执行|走|安排|推进|学习|开始|实践|优化方案|方案|计划|重排|排期|试){0,10}",tail[match.end():][:80]):continue
                found[name]=(label,idx if label=="学习" else None)
    if len(found)>1 or unclear:
        choices="，还是".join(f"{label}中的「{name}」" for name,(label,_) in found.items())
        q=f"你想改选的是{choices}？" if choices else "你指的是哪个职业或学习路线？请告诉我具体名称。"
        return dict(ask=q+"确认前保留原方案和预算。")
    if found:
        name,(_,index)=next(iter(found.items()))
        return dict(index=index) if index is not None else dict(career=name)
    if focus and any(p.startswith(focus) for p in parts) and not POSITION.search(focus):
        # An unseen target can be investigated, never silently mapped to a priced route.
        if len(focus)>=2 and not re.search("原计划|时间|小时|备选|另外|方向[一二三]|还是|或者",focus):
            return dict(career=focus)
    return {}


def resolve_change(c,ev,plan,route,prior=()):
    if not getattr(c,"cooperative",False) or not route or ev.get("material_ids"):return {}
    if ev.get("uncertain_time"):
        v=ev["uncertain_time"]
        return dict(ask=f"周末的 {v['weekend']:g} 小时是两天合计，还是每天都能投入？"
                    f"按工作日计算，两种情况分别是每周 {v['total']:g} 和 {v['daily']:g} 小时。请确认每周总时数。")
    text=ev["text"]
    previous=next((e["clarification"] for e in reversed(prior) if e.get("clarification")
                   and not e.get("uncertain_time") and not e.get("retired_by")), "")
    question=ev.get("reply_to") or previous
    if ev.get("key") and "方向" not in question and "改选" not in question:return {}
    if "改选" in question:
        answer=re.sub(r"^(?:我说的是|指的是|我指的是|是)","",text).strip(" 。！")
        if any(answer in (name,alias(name)) for name in re.findall("「([^」]+)」",question)):
            text="我选择"+answer
    if ev["kind"] not in ("history","question","direction","preference","eligibility","time","discussion","ownership","lookup","plan"):return {}
    if ev["kind"]=="history" and not decisions(text):return {}
    order=next((a["ranking"]["order"] for a in reversed(c.artifacts) if not a.get("branch")
                and a.get("ranking",{}).get("order") and not a.get("superseded")),[])
    return alternatives(text,plan,order,route)
