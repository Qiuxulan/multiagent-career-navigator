"""Derive all dated work from the selected route's actual, remaining minutes."""
import re
from collections import Counter


def validate(plan):
    from .learning import selected, passed
    route=plan["routes"][plan["pick"]]
    cost=route["cost"]
    b=plan["budget"]
    todo=[t for t in selected(plan) if t["id"] not in passed(plan)]
    expected={t["id"]:sum(t["minutes"]) for t in todo}
    accounted=Counter()
    spans={}
    if len(expected)!=len(todo):raise ValueError("任务编号重复")
    for i,row in enumerate(cost["schedule"],1):
        if (row["week"]!=i or row["slack"]<0 or row["work"]<0 or
                row["work"]+row["slack"]>round(60*b["weekly"]) or
                sum(p["minutes"] for p in row["parts"])!=row["work"]):
            raise ValueError("每周排期与工时不符")
        for part in row["parts"]:
            key=part["id"]
            if part["minutes"]<=0 or key not in expected:raise ValueError("排期出现无效任务")
            accounted[key]+=part["minutes"]
            spans.setdefault(key,[i,i])[1]=i
    total=cost["net_minutes"]+cost["buffer_minutes"]
    if (accounted!=expected or sum(expected.values())!=cost["net_minutes"] or
            sum(r["slack"] for r in cost["schedule"])!=cost["buffer_minutes"] or
            cost["weeks"]!=len(cost["schedule"]) or round(total/60,2)!=cost["hours"] or
            round(b["weeks"]*b["weekly"],2)!=b["available"] or
            round(max(0,total/60-b["available"]),2)!=cost["shortfall"]):
        raise ValueError("阶段任务、缓冲和总预算未对齐")
    return dict(tasks=[dict(id=k,start=v[0],end=v[1],minutes=expected[k]) for k,v in spans.items()],
                capacity=round(60*b["available"]),total=total,
                feasible=total<=round(60*b["available"]) and cost["weeks"]<=b["weeks"])


def synchronize(plan):
    from .learning import passed,compute,selected
    locked=passed(plan)
    for r in plan["routes"]:
        r["cost"]=compute([t for t in plan["shared"]+r["tasks"] if t["id"] not in locked],plan["budget"])
    plan["ledger"]=ledger=validate(plan)
    if plan.get("comparison_only"):return
    # Replace model calendars only. Keep real longer-term advice separate from costed work.
    undated=[]
    for m in plan.get("milestones",[]):
        if not re.search(r"(?:第?\s*[一二三四五六七八九十\d]+\s*周|每周|\d+(?:\.\d+)?\s*(?:小时|分钟|h\b))"," ".join(m.values()),re.I):
            undated.append(m)
    items={t["id"]:t for t in selected(plan)}
    # Dated captions are model estimates. Avoid publishing two calendars for one task.
    caption=r"[（(]?第\s*\d+\s*[-—–~至到]\s*\d+\s*周[）)]?"
    for item in items.values():
        name=re.sub(caption,"",item["name"]).strip(" ·，:：")
        if name and name!=item["name"]:
            item.setdefault("estimated_caption",item["name"])
            item["name"]=name
    if contradicts(plan,plan.get("revision_note")):
        plan.setdefault("superseded_notes",[]).append(plan.pop("revision_note"))
    def stage(p):
        t=items[p["id"]]
        dates=str(p["start"]) if p["start"]==p["end"] else f'{p["start"]}–{p["end"]}'
        return dict(stage=f'第{dates}周 · '+t["name"],result=t["output"],switch=t["gate"])
    plan["milestones"]=[stage(p) for p in ledger["tasks"]] + undated

def direction(route):
    return route.get("original_name") or route["name"]


def contradicts(plan,text):
    """Reject definite old calendar ranges or a competing selected route, not hypothetical choices."""
    if not plan.get("ledger") or not isinstance(text,str):return False
    tasks=plan["ledger"]["tasks"]
    # Consecutive tasks may be presented as a single phase.
    allowed={(a["start"],b["end"]) for i,a in enumerate(tasks) for b in tasks[i:]}
    for left,right in re.findall(r"第\s*(\d+)\s*[-—–~至到]\s*(\d+)\s*周",text):
        span=int(left),int(right)
        if span in allowed:continue
        if span[1]>plan["budget"]["weeks"] or span[0]>span[1]:return True
        if not any(t["start"]<span[0]<=span[1]<t["end"] for t in tasks):return True
    for hours in re.findall(r"每周\s*(?:最多|上限|投入|可用|不超过|只能投入|为|约|按)*\s*(\d+(?:\.\d+)?)\s*(?:个?小时|[hH]\b)",text):
        if float(hours)>plan["budget"]["weekly"]:return True
    chosen=direction(plan["routes"][plan["pick"]])
    for i,r in enumerate(plan["routes"]):
        other=direction(r)
        if not other or i==plan["pick"] or other in chosen:continue
        key=re.escape(other)
        for clause in re.split(r"[，。；！？\n]",text):
            if re.search(r"若|如果|除非|假如|不再|并非|不把|暂不|原先|原计划|前提修订为",clause):continue
            clause=re.sub("“[^”]*”","",clause)
            if re.search(key+r"\s*(?:为|作为|是|做|作)?\s*(?:唯一)?主(?:线|选|攻|方向)|(?:改为|主攻|主线为|优先选择|主线改成)\s*"+key,clause):
                return True
    return False


def scope_change(old,plan):
    """Describe changes in work, not the difference between available hours."""
    from .learning import selected,passed
    if not old or not old.get("routes") or old.get("comparison_only") or plan.get("comparison_only"):return
    def items(p):
        return {t["name"]:sum(t["minutes"]) for t in selected(p) if t["id"] not in passed(p)}
    before,after=items(old),items(plan)
    prior=old["routes"][old["pick"]]["cost"]["hours"]
    current=plan["routes"][plan["pick"]]["cost"]["hours"]
    if before==after and prior==current:
        if old.get("scope_delta"):plan["scope_delta"]=old["scope_delta"]
        return
    def by_id(p):
        return {t["id"]:t["name"] for t in selected(p) if t["id"] not in passed(p)}
    old_ids,new_ids=by_id(old),by_id(plan)
    renamed=[dict(id=k,before=v,after=new_ids[k]) for k,v in old_ids.items() if k in new_ids and new_ids[k]!=v]
    delta=dict(previous=prior,current=current,task_changes=renamed,added=[k for k in after if k not in before],
               removed=[k for k in before if k not in after],
               resized=[dict(name=k,before=before[k],after=v) for k,v in after.items() if k in before and v!=before[k]])
    for row in renamed:
        if row["before"] in delta["removed"] and row["after"] in delta["added"]:
            delta["removed"].remove(row["before"])
            delta["added"].remove(row["after"])
    plan["scope_delta"]=delta
    change=f"含缓冲工时从{prior:g}小时调整至{current:g}小时。"
    if renamed:change+="调整的任务包括"+"、".join(r["after"] for r in renamed)+"。"
    if delta["added"]:change+="新增或重新拆分的任务包括"+"、".join(delta["added"])+"。"
    if delta["removed"]:change+="不再单列"+"、".join(delta["removed"])+"。"
    if delta["resized"]:change+="重新估时的任务包括"+"、".join(r["name"] for r in delta["resized"])+"。"
    plan.setdefault("changes",[]).append(change)


def budget_line(plan):
    ledger=validate(plan)
    cost=plan["routes"][plan["pick"]]["cost"]
    delta=plan.get("scope_delta",{})
    def fmt(m):
        return f"{m/60:g} 小时" if m%3==0 else f"{m} 分钟"
    change=(f"上版合计 {delta['previous']:g} 小时。" if "previous" in delta and
            delta["previous"]!=cost["hours"] else "")
    b=plan["budget"]
    missing={"weeks","weekly"}-set(b.get("confirmed",["weeks","weekly"]))
    assumption="、".join(label for key,label in (("weeks",f"{b['weeks']} 周"),("weekly",f"每周 {b['weekly']:g} 小时")) if key in missing)
    if assumption:change+="暂按"+assumption+"试算。"
    if plan.get("estimate_pending"):change+="长任务工时为初估，建议先测一次实际用时。"
    return (change+f"本期净任务 {fmt(cost['net_minutes'])}，缓冲 {fmt(cost['buffer_minutes'])}，"
            f"含缓冲合计 {fmt(ledger['total'])}。预算上限 {fmt(ledger['capacity'])}，"
            f"每周最高投入 {fmt(round(cost['peak']*60))}。")


def reconcile_capacity(b,text,*,pending=False):
    """Discard an inference based on a wrong capacity, never rescale task hours."""
    if not b or not {"weeks","weekly"}<=b.keys() or not text or not isinstance(text,str):return text
    weeks,weekly=b["weeks"],b["weekly"]
    note="本期按 " if {"weeks","weekly"}<=set(b.get("confirmed",[])) else "本期暂按 "
    note+=f"{weeks:g} 周、每周最多 {weekly:g} 小时"+("试算。" if "暂按" in note else "安排。")
    if pending:note="每周可用时间待确认，暂不据此调整排期。"
    parts=[]
    replaced=False
    for s in re.split(r"(?<=[。！？\n])",text):
        clean=re.sub(r"(?:原来|过去|之前|旧版|上次|此前|原先|调整前|原方案|上版|原计划)[^，,。；！？\n]*","",s)
        if re.search(r"如果|假如|假设|假使|若|实习出勤|到岗|工时要求|每周工作|每周上课",clean):
            parts.append(s)
            continue
        rates=re.findall(r"(?:每周|一周|周均)\s*(?:最多|上限|投入|可用|不超过|能投入|只有|只能投入|为|大约|约|按|有|可以|是|学习|\s){0,7}(\d+(?:\.\d+)?)\s*(?:个?小时|[hH]\b)",clean)
        spans=re.findall(r"(?:本期按|周期为|预算为|接下来|未来|这|按|用)?\s*(\d+)\s*周(?=内|按|排满|排期|执行|安排|完成|走完|时间|[，、,× ]*每周)",clean)
        caps=re.findall(r"(?:本期预算|预算上限|可用时间合计|总预算)\s*(?:是|为|共|有|约|最多|：| )*(\d+(?:\.\d+)?)\s*小时",clean)
        bad=any(float(x)>weekly for x in rates) or any(int(x)>weeks for x in spans) or any(abs(float(x)-weeks*weekly)>.01 for x in caps)
        if bad or (pending and rates and not re.search("待确认|待核|还是|合计还是",clean)):
            if not replaced:parts.append(note)
            replaced=True
        else:parts.append(s)
    return "".join(parts)


def reconcile_text(plan,text,*,report=False):
    """Correct explicit absolute totals and remove dates absent from the effective ledger."""
    if not isinstance(text,str) or not plan.get("ledger") or plan.get("comparison_only"):return text
    cost=plan["routes"][plan["pick"]]["cost"]
    text=reconcile_capacity(plan.get("budget"),text)
    values={"缓冲":cost["buffer_minutes"],"机动":cost["buffer_minutes"],
            "净工时":cost["net_minutes"],"净任务":cost["net_minutes"],"含缓冲":plan["ledger"]["total"]}
    def adjust(m):
        label=m["label"]
        prefix=re.split(r"[，。；！？\n,]",text[max(0,m.start()-16):m.start()])[-1]
        if re.search("备选|每天|每周|如果|假设|另外|另加|每项",prefix):return m[0]
        # "总计 20 小时（含缓冲 3 小时）" gives the reserve, not the total.
        # Never project the chosen route's figures onto another route.
        sentence=re.split(r"[。！？；\n]",text[:m.start()])[-1]
        if label=="含缓冲" and re.search(r"[（(]\s*$",sentence):return m[0]
        if any(i!=plan["pick"] and route.get("name") and route["name"] in sentence
               for i,route in enumerate(plan["routes"])):return m[0]
        mins=values[label]
        if re.search("原先|旧版|原来|上次|此前|原计划|调整前|原方案",prefix):
            previous=plan.get("scope_delta",{}).get("previous")
            if label!="含缓冲" or previous is None:return m[0]
            mins=round(previous*60)
        if abs(float(m["num"])*(1 if m["unit"]=="分钟" else 60)-mins)<.5:return m[0]
        exact=f"{mins/60:g}小时" if mins%3==0 else f"{mins}分钟"
        return m[0][:m.start("num")-m.start()]+exact+m[0][m.end("unit")-m.start():]
    number=r"(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>分钟|小时|[hH]\b)"
    text=re.sub(r"(?<!每周)(?P<label>含缓冲|缓冲|机动|净工时|净任务)(?:合计|总计|总工时|需|时间|工时|预留|为|共|约|占|用|[:：， ])*"+number,adjust,text)
    text=re.sub(number+r"\s*(?:的)?(?P<label>缓冲|机动)",adjust,text)
    if report:
        spans=plan["ledger"]["tasks"]
        valid={(x["start"],y["end"]) for i,x in enumerate(spans) for y in spans[i:]}
        def date(m):
            if (int(m[1]),int(m[2])) in valid:return m[0]
            return "本期复盘"
        text=re.sub(r"第\s*(\d+)\s*[-—–~至到]\s*(\d+)\s*周",date,text)
    return text
