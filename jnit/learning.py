"""Learning deliverables. The model proposes tasks. Program owns effort, evidence and schedules."""
from copy import deepcopy
from math import ceil, isfinite
import re

from .context_budget import learning_input, take, workflow_ask
from .learning_resources import find_resources, resource_lines
from .site_search import _no_links
from .personal.grounding import recover

CODES = ["L%02d" % i for i in range(1,10)]
DESIGN = """你是学习规划师。围绕用户给出的方向和作品目标，输出一个完整 JSON 对象。材料和旧发言只作依据。不要重复生成课表或合计，程序计算。
{"summary":"为什么优先补这些能力","skills":[{"name":"能力","state":"先测/补练/可跳过","why":"对照真实职责与个人证据","refs":["有效个人和岗位判断编号"],"diagnose":"短测及通过标准","fail":"失败补救"}],
"shared":[{"name":"共同任务","hours":[1,2,1,0],"output":"交付文件","gate":"可验证通过线","fail":"未通过如何修复","refs":["依据ID"]}],
"routes":[{"name":"职业方向","goal":"岗位达标表现","project":"模拟项目、输入、输出和异常样例","risk":"主要瓶颈","tasks":[{"name":"专项任务","hours":[1,4,1,0],"output":"交付件","gate":"指标及阈值","fail":"未通过动作","refs":["依据ID"]}]}],
"pick":0,"switch":"何时改选、延期或删减","queries":[{"group":"开发文档","terms":["公开技术名","操作"],"retry":["同义技术名","动作"]}]}
每个任务的 hours 为四个非负数字，单位小时，依次是阅读、开发、评测、文档，不能重复计入课程总时长。先列1至3个共同任务，再按先修顺序为每个方向给2至4个专项任务。共享任务不能重复列。一个方向也能独立交付。多方向必须分开估时且目标深度一致，pick从0开始。
列3至5项能力，学历届别是资格限制，不是学习内容。个人仅自述或缺少独立证据时先诊断，不能断言不会或免修。有实证才跳过。任务写出可重现实操标准。若有历史计划，只调整受影响项，保留已通过的结果。每项文字不超过70字。refs只用输入里出现的ID，自述使用USER_GOAL。只生成2组具体公开技术关键词，每组2至4短词，不带站点、个人信息、路径、标点。"""

DESIGN += """若还缺只有用户能回答的信息，可加 clarify 对象，含 question 和 reason。时间由系统单独询问，无须重复。不要在说明、任务名、验收条件、调整建议里写总时数和周数，以程序计算为准。project 要包括数据来源、对照基线和复现办法。任务可以增加单独的 basis 字段描述估时依据，例如要编写几条用例、对照几个基线，不给总时间。"""


def clean(v,limit=160):
    return _no_links(v).replace("|","／").replace("\n"," ").strip()[:limit] if isinstance(v,str) else ""


def number(text):
    if not text:return 0
    if text.isdigit() or '.' in text:return float(text)
    s=text.replace("两","二")
    digits="零一二三四五六七八九"
    if "十" in s:
        a,b=s.split("十",1)
        return (digits.find(a) if a else 1)*10+(digits.find(b) if b else 0)
    return digits.find(s)


def budget(goal, previous=None):
    """Only explicit user statements change the time constraints."""
    previous=previous or {}
    values={"weeks":6,"weekly":8,"reserve":20,**{k:previous[k] for k in ("weeks","weekly","reserve") if k in previous}}
    # Approximate study months only. Recruitment duration is a separate constraint.
    goal="\n".join(re.sub(r"(\d+|[一二三四五六七八九十两]+)个月",
          lambda m:f'{number(m[1])*4:g}周',part) if re.search("准备|学习|计划|调整|改成|复习",part)
          and not re.search("连续实习|到岗|出勤|实习时长",part) else part for part in goal.splitlines())
    # An ordinal in a question about the schedule is not a new total duration.
    goal=re.sub(r"第\s*(?:\d+|[一二三四五六七八九十两]+)\s*(?:个)?(?:星期|周)", "该周",goal)
    confirmed=set(previous.get('confirmed',[]))
    num=r"(\d+(?:\.\d+)?|[一二三四五六七八九十两]{1,3})"
    # Compact weekly availability, excluding statements which explicitly give a total.
    goal=re.sub(r"(?<!每)(\d+|[一二三四五六七八九十两]+)\s*周[\s，,×x*]*(?=(?:\d+(?:\.\d+)?|[一二三四五六七八九十两]+)\s*(?:个)?(?:小时|h\b))",r"\1周，每周",goal,flags=re.I)
    patterns={"weeks":r"(?<!每)(?<!每个)"+num+r"\s*(?:个)?(?:星期|周)(?![一二三四五六日])",
              "weekly":r"(?:每周|一周|每星期)[^。；，\n\d]{0,12}?"+num+r"\s*(?:个)?(?:小时|h\b)",
              "reserve":r"(?:缓冲|预留)[^。；，\n\d]{0,5}?"+num+r"\s*[%％]"}
    for k,p in patterns.items():
        found=[m[1] for m in re.finditer(p,goal,re.I) if not (k=="weeks" and m[1] in ("1","一")
               and re.match(r"[^。，；\n]{0,8}"+num+r"\s*(?:个)?(?:小时|h\b)",goal[m.end():],re.I))]
        if found:
            n=number(found[-1])
            if (k=="reserve" and 0<=n<=100) or (k=="weekly" and 0<n<=168) or (k=="weeks" and 1<=n<=260 and n==int(n)):
                values[k]=int(n) if k=="weeks" else n
                confirmed.add(k)
    values["confirmed"]=sorted(confirmed)
    values["available"]=round(values["weeks"]*values["weekly"],2)
    return values


def compute(tasks, constraints):
    """A task may span weeks. Totals use minutes. Allocate slack proportionally."""
    components=[sum(t['minutes'][i] for t in tasks) for i in range(4)]
    total=sum(components)
    spare=ceil(total*constraints['reserve']/6000)*60
    capacity=max(1,round(constraints["weekly"]*60))
    weeks=ceil((total+spare)/capacity)
    if weeks>520:raise ValueError("任务跨度过长，请拆成更小的目标")
    rows=[]
    i,used=0,0
    for w in range(weeks):
        limit=min(capacity,total+spare-w*capacity)
        slack=((w*capacity+limit)*spare//(total+spare) - w*capacity*spare//(total+spare))
        work=limit-slack
        if w==weeks-1:
            work=total-sum(r["work"] for r in rows)
            slack=limit-work
        todo=work
        parts=[]
        while todo>0 and i<len(tasks):
            item=tasks[i]
            mins=min(sum(item["minutes"])-used,todo)
            todo-=mins; used+=mins
            parts.append(dict(id=item["id"],minutes=mins))
            if used>=sum(item["minutes"]):
                i+=1;used=0
        rows.append(dict(week=w+1,work=work,slack=slack,parts=parts))
    return dict(components=components,net_minutes=total,buffer_minutes=spare,
                hours=round((total+spare)/60,2),weeks=weeks,
                shortfall=round(max(0,(total+spare)/60-constraints["available"]),2),
                peak=round(max((r['work']+r['slack'] for r in rows),default=0)/60,2),schedule=rows)


def latest(history):
    for t in reversed(history.get("已有发言",[])):
        item=t.get("artifact",{}).get("learning")
        if item and item.get("routes"):
            return item


def inputs(history,dispatch,task,reviewing=False):
    h=history
    if not dispatch:
        h=dict(history,协作状态={"artifacts":[t['artifact'] for t in history.get('已有发言',[]) if t.get("artifact")]})
    args=[]
    personal_turns=[t for t in reversed(h.get("已有发言",[])) if t.get("personal")]
    if reviewing:
        # An older portfolio excerpt cannot certify a newly submitted milestone.
        personal_turns=personal_turns[:1]
    for reduced in (False,True):
        data=learning_input(task,h,dispatch or {"intent":"独立规划"},reduced=reduced)
        from .capabilities import share
        share(data,history)
        data.pop("允许的后续动作",None)
        data.pop("待解决",None)
        if not dispatch:data.pop("调度指令",None)
        data["个人佐证"]=take((dict(id=c.get("id"),fact=clean(c.get("fact")),state=c.get("status"),
                                  provenance=c.get("provenance"),quote=str(c.get("quote",""))[:125])
                                for t in personal_turns for c in t.get('personal',{}).get('claims',[])
                                if c.get("status") not in ("stale","superseded")),600 if reduced else 1300)
        if "_study" in h:
            data["文件前提"]=h["_study"]["notes"]
            if any(c["type"]=="group_probe" for c in h["_study"]["calculations"]):
                data["本次练习限定"]="唯一必做数据是 S2 的两列合成表，只有 category 和 amount，严禁加入年份、其他字段、因果问答、文件中原有数据范围和真实接口固定回答。只用本地 SQL/CSV 对照，复用项目中的可核对查询思路。真实接口、真库和对话检查均为后续可选扩展。"
            data["实际表头"]=[c["columns"] for c in h["_study"]["calculations"] if "columns" in c]
            data["个人佐证"]=[dict(id=c["id"],fact=c["fact"],quote=c["quote"][:115 if reduced else 210],
                                 state=c["status"],provenance=c["provenance"]) for c in h["_witness"]["claims"]]
        old=latest(history)
        if old:
            data["上次方案"]=snapshot(old)
        args.append(data)
    return args


def snapshot(plan):
    return {"约束":plan["budget"],"选择":plan["pick"],"对比":[
        {"方向":r["name"],"项目":r["project"],"总小时":r["cost"]["hours"],"缺口":r["cost"]["shortfall"]}
        for r in plan["routes"]],"验收":[[t["id"],t["name"],t["gate"]] for t in selected(plan)][:7],
        "复验":plan.get("reviews",[])[:5]}


def selected(plan):
    return plan["shared"]+plan["routes"][plan["pick"]]["tasks"]


def passed(plan):
    return {v["task"] for v in plan["reviews"] if v["verdict"]=="材料通过" and v.get("quote")}


def personal_proof(row):
    return row.get("state")=="supported" and row.get("provenance") in {"本人分工","材料事实"}


def normalize(raw, data, limits):
    valid={"USER_GOAL"}
    supported=set()
    for row in data.get("上游依据",[])+data.get("个人佐证",[]):
        if row.get("id"):
            valid.add(row["id"])
            if personal_proof(row) and (row.get('role')=="个人分析" or row in data.get("个人佐证",[])):
                supported.add(row["id"])
    def refs(r):
        ids=r.get("refs")
        return [i for i in ids if isinstance(i,str) and i in valid][:6] if isinstance(ids,list) else []
    def tasks(rows,prefix):
        result=[]
        for item in rows:
            hh=item.get("hours")
            if not isinstance(hh,list) or len(hh)!=4 or any(type(h) not in (int,float) or not isfinite(h) or not 0<=h<=300 for h in hh):
                raise ValueError("任务估时必须包含四项非负时数")
            mins=[round(h*60) for h in hh]
            if not sum(mins):continue
            limit=1200 if "文件前提" in data else 160
            body={k:clean(item.get(k),limit) for k in ["name","output","gate","fail"]}
            if not all(body.values()):raise ValueError("学习任务缺少交付或验收条件")
            result.append(dict(**body,id=prefix+str(len(result)+1),minutes=mins,refs=refs(item),basis=clean(item.get("basis"),limit if "文件前提" in data else 90)))
        return result
    common=tasks(raw.get("shared",[]),"T")
    routes=[]
    for i,r in enumerate(raw["routes"][:4]):
        own=tasks(r.get("tasks",[]),chr(65+i))
        body={k:clean(r.get(k),220) for k in ["name","goal","project","risk"]}
        if not own or not all(body.values()):raise ValueError("路线缺少实践项目、任务或预期目标")
        route=dict(**body,tasks=own,cost=compute(common+own,limits))
        if r.get("dependencies") and isinstance(r["dependencies"],dict) and "画像条目" in data:
            from .profile_impact import fingerprint, task_inputs
            route["dependencies"]=dict(r["dependencies"],tasks=fingerprint(task_inputs(own)))
        route_deferred=[clean(row["deferred"],200) for row in (raw,r)
                        if row.get("original_minutes") and isinstance(row.get("deferred"),str)]
        if route_deferred:
            route["deferred"]=route_deferred
            route["original_minutes"]=raw.get("original_minutes",sum(sum(t["minutes"]) for t in common))+r.get("original_minutes",sum(sum(t["minutes"]) for t in own))
        routes.append(route)
    if not routes:raise ValueError("没有可验证的学习路线")
    skills=[]
    for r in raw.get("skills",[])[:8]:
        ids=refs(r)
        state=r.get("state")
        if state not in ("补练","可跳过","先测") or (state=="可跳过" and not supported.intersection(ids)):
            state="先测"
        skills.append(dict(name=clean(r.get("name")),state=state,why=clean(r.get("why")),
                           diagnose=clean(r.get("diagnose")),fail=clean(r.get("fail")),refs=ids))
    if not skills:raise ValueError("缺少起点诊断")
    idx=raw.get("pick")
    if type(idx)!=int or idx not in range(len(routes)):idx=0
    return dict(summary=clean(raw.get("summary"),350),budget=limits,shared=common,routes=routes,skills=skills,
                pick=idx,switch=clean(raw.get("switch")),version=1,
                queries=raw.get("queries",[]),resources=[],reviews=[])


def render(plan,compare=False):
    b=plan["budget"];r=plan["routes"][plan["pick"]];cost=r["cost"]
    lines=["### L01　目标与选择",plan["summary"],f'优先试做 **{r["name"]}**。{r["goal"]}',
           "### L02　起点与诊断"]
    for s in plan["skills"]:
        lines.append(f'- **{s["name"]} · {s["state"]}**　{s["why"]}。{s["diagnose"]}。未通过则{s["fail"]}　[{", ".join(s["refs"]) or "待核"}]')
    lines+=["### L03 / L07　"+("剩余" if passed(plan) else "")+"准备成本（小时）",
            "| 方向 | 阅读 | 实现 | 评测 | 文档 | 缓冲 | 总投入 | 最少周数 | 超预算 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for opt in plan["routes"]:
        c=opt["cost"]
        lines.append("| "+" | ".join([opt["name"]]+[f"{n/60:g}" for n in c["components"]+[c["buffer_minutes"]]]+
                         [str(c["hours"]),str(c["weeks"]),str(c["shortfall"])])+" |")
    assumed="、".join(v for k,v in [("weeks","周期"),("weekly","每周时数"),("reserve","缓冲")] if k not in b["confirmed"])
    lines.append(f'{b["weeks"]} 周 × 每周 {b["weekly"]:g} 小时，预算 {b["available"]:g} 小时，返工缓冲 {b["reserve"]:g}%。'+
                 (f'{assumed}为试算假设。' if assumed else "采用用户条件。"))
    lines.append("任务估时按分钟合计，返工缓冲向上取整到小时。资源标称时长单列，避免与练习重复计入。")
    if "reserve_minutes" in b:
        lines[-2:]=[f'周期 {b["weeks"]} 周，每周 {b["weekly"]:g} 小时，其中机动 {b["reserve_minutes"]} 分钟。'+
                    (f'{assumed}为试算假设。' if assumed else "采用用户条件。"),"任务时间按分钟汇总。"]
    for opt in plan["routes"]:
        if opt.get("deferred"):
            lines.append(f'{opt["name"]} 原方案净工时 {opt["original_minutes"]/60:g} 小时，本期推迟'+"、".join(opt["deferred"]))
    if len(plan["routes"])>1:
        common=sum(sum(t["minutes"]) for t in plan["shared"] if t["id"] not in passed(plan))
        union=common+sum(sum(t["minutes"]) for o in plan["routes"] for t in o["tasks"] if t["id"] not in passed(plan))
        lines.append(f'共同基础 {common/60:g} 小时，各做一次且共用基础预计 {union/60+ceil(union*b["reserve"]/6000):g} 小时（含缓冲）。')
    for o in plan["routes"]:
        if "reserve_minutes" in b:
            lines.append("风险与应对　"+o["risk"])
            continue
        low,high=[round(n+ceil(n*b["reserve"]/100),1) for n in (o["cost"]["net_minutes"]*k/60 for k in (0.8,1.2))]
        lines.append(f'- {o["name"]}　{" → ".join(t["name"] for t in o["tasks"])}。瓶颈　{o["risk"]} 净工时上下浮动 20% 时，含缓冲约 {low:g}–{high:g} 小时。')
    if compare:
        lines.append("调整条件　"+plan["switch"])
        return re.sub("。{2,}","。","\n".join(lines))
    lines+=["### L04　周任务",f'周峰值 {cost["peak"]:g} 小时，按下表顺序完成先修。']
    if passed(plan):
        lines.append("已按材料通过的任务扣减剩余投入，实际运行仍需自行验证。")
    by_id={t["id"]:t for t in selected(plan)}
    for t in selected(plan):
        state="已通过，剩余 0h" if t["id"] in passed(plan) else f'预计 {sum(t["minutes"])/60:g}h'
        lines.append(f'- {t["id"]} {t["name"]} · {state}　{t.get("basis") or t["output"]}')
    for w in cost["schedule"]:
        blocks="、".join(f'{item["id"]} {by_id[item["id"]]["name"]} {item["minutes"]/60:.2f}h' for item in w['parts'])
        lines.append(f'- 第 {w["week"]} 周　{blocks}，预留 {w["slack"]/60:.2f}h'+('（需延期）' if w["week"]>b["weeks"] else ''))
    if plan["resources"] or plan.get('requested'):
        lines+=resource_lines(plan["resources"])
    lines+=["### L06　实践项目",r["project"],"### L08　验收与未通过处理"]
    for t in selected(plan):
        lines.append(f'- **{t["id"]} {t["name"]}**　提交 {t["output"]}。通过条件　{t["gate"]}。未通过　{t["fail"]}。'+
                     ("依据 "+", ".join(t["refs"]) if t["refs"] else "规划估计"))
    lines+=["### L09　复盘与改期",plan["switch"]]
    if cost["shortfall"]:
        lines.append(f'当前方案超预算 {cost["shortfall"]}h。保留验收条件，至少延至第 {cost["weeks"]} 周，或与职业匹配重新确定范围。')
        delayed=list(dict.fromkeys(x["id"] for w in cost["schedule"][b["weeks"]:] for x in w["parts"]))
        if delayed:
            lines.append("预算内尚不能完成的任务　"+"、".join(i+" "+by_id[i]["name"] for i in delayed)+"。")
    lines+=["- "+v for v in plan.get("changes",[])]
    lines+=["- "+v for v in plan.get("worklog",[])]
    lines+=["- "+v["task"]+" · "+v["verdict"]+"　"+v["reason"]+"　"+v["next"] for v in plan["reviews"]]
    return re.sub("。{2,}","。","\n".join(lines))


def reprice(plan, limits):
    result=deepcopy(plan)
    result["budget"]=limits
    result["version"]+=1
    done=passed(result)
    for r in result["routes"]:
        r["cost"]=compute([t for t in result["shared"]+r["tasks"] if t["id"] not in done],limits)
    return result


def track_effort(plan, text):
    """Change estimates only for tasks with both explicitly reported actual and remaining effort."""
    for item in selected(plan):
        k=item["id"]
        if k in passed(plan):continue
        pattern=rf"(?<![A-Za-z0-9]){k}(?!\d)[^。\n；]{{0,16}}?(?:实际|已用|已花|花了|用时)\D{{0,5}}?(\d+(?:\.\d+)?)\s*(?:小时|h)[^。\n；]{{0,10}}?(?:还需|还要|剩余|还剩)\D{{0,4}}?(\d+(?:\.\d+)?)\s*(?:小时|h)"
        m=re.search(pattern,text,re.I)
        if not m:continue
        used,left=map(float,m.groups())
        if not (0<=used<=300 and 0<left<=300):continue
        total=sum(item["minutes"])
        vals=[round(v*left*60/total) for v in item["minutes"]]
        vals[vals.index(max(vals))]+=round(left*60)-sum(vals)
        if min(vals)<0 or not sum(vals):continue
        item["minutes"]=vals
        plan.setdefault("worklog",[]).append(f"{k} 实际已用 {used:g}h，按你报告的剩余 {left:g}h 调整，四类投入沿用原比例。已用时间不计入后续预算。")
        plan["worklog"]=plan["worklog"][-12:]
    return reprice(plan,plan["budget"])


def check_work(model,plan,data,short):
    prompt="""只复核上传的作品材料与任务验收标准，不执行代码。按每个任务给出一条 verdict。明确区分团队成果、本人完成、自述和待验证。
只有当前个人材料的已核实判断及其原文直接覆盖通过条件才能标材料通过。不得推断程序实际跑通。没有证据标待验证。
返回JSON {"answer":"本轮总体结论","reviews":[{"task":"任务编号","verdict":"材料通过/待验证/需返工","reason":"逐项解释","next":"最小补测","ref":"个人佐证中编号","quote":"对应连续原文"}]}"""
    result=workflow_ask(model,"path.review",prompt,data,short)
    claims={c["id"]:c for c in reversed(data["个人佐证"]) if c.get("id")}
    verdicts={v["task"]:v for v in result.get("reviews",[]) if isinstance(v,dict) and isinstance(v.get("task"),str)}
    checks=[]
    for task in selected(plan):
        item=verdicts.get(task["id"],{})
        c=claims.get(str(item.get("ref")),{})
        quote=recover(c.get("quote",""),item.get('quote')) or ""
        valid=len(quote)>=5 and personal_proof(c)
        if data.get("独立复验"):
            valid=valid and bool(re.search("实测|实收结果|实际输出|测试结果|实际结果|复现结果|运行结果|核对记录|测试通过|复验记录|tests? passed",c.get("quote",""),re.I))
        state=item.get("verdict")
        if not valid or state not in ("材料通过","需返工"):
            state="待验证"
        checks.append(dict(task=task['id'],verdict=state,reason=(clean(item.get('reason')) if valid else "未匹配到可归属本人的原文") or "缺少独立证据",
                           next=clean(item.get("next"),1200 if data.get("独立复验") else 160) or task["gate"],ref=c.get('id'),quote=quote if valid else ""))
    plan["reviews"]=checks
    plan["changes"]=[f"作品复验 · {len(passed(plan))} 项材料通过，其余任务保留在待办中。","材料通过只表示有对应的文档或记录，未实际运行上传的代码。"]
    plan.update(reprice(plan,plan["budget"]))


def want_review(text, *, standalone=False):
    if re.search("验收方法|验收标准|验收要求|验收方式|怎么验收",text) and not re.search("已提交|已经完成|帮我验收|复验|复测",text):
        return False
    if standalone and re.search(r"(?:我|已).{0,9}(?:交了|上传|提交|完成了).{0,15}(?:项目|作业|成果|代码|报告)", text):
        return True
    return bool(re.search(r"复验|复测|(?:验收|检查|复核).{0,9}(作品|项目|成果|材料|代码|作业|练习)|(?:我|已).{0,9}(?:交了|上传|提交|完成了).{0,15}(?:项目|作业|成果|代码|报告).{0,18}(?:验收|判分|评分|过关|达标|合格)|(?:作品|材料|项目|代码|作业|练习).{0,8}(?:达标|验收|合格|完成了|做完了|写完了)|(?:我|已经).{0,6}(?:做完|写完|交上来|交作业).{0,12}(?:看看|验|通过|达标)",text))


def course_only(task):
    return bool(re.search(r"找课|只.{0,5}(?:课程|资源|教程)|(?:搜索|搜集|推荐|查找|找).{0,12}(?:课程|教程|学习资源)",task)
                and not re.search(r"同时|学习计划|学习路线|项目计划|怎么安排|工时|实践项目|按周|每周|每星期|重排|规划|排期|验收|面试作品|机动|安排到|阶段任务",task))


def course_reply(model,data,short,online):
    from .agents import Reply
    rows,sources,trace=[],[],None
    if online:
        q=workflow_ask(model,"path.queries","""按技能缺口、语言和限制选择正式课程与可上手的教程。
仅返回 JSON {"queries":[{"group":"课程与教程","terms":["技术名","动作"],"retry":["同义词","另一个动作"]}]}。
只列两组公开技术词，不得带姓名、项目名、站点、路径、查询命令或网址。""",data,short)
        rows,sources,trace=find_resources(model,q["queries"],"single",courses=True)
    artifact=dict(status="done" if rows else "partial",products=["L05"],resources=rows,sources=sources,
                  findings=[dict(product="L05",statement=r["chapter"]+" "+r["use"],state="supported",
                                 quote=r["quote"],evidence_refs=[r["id"]]) for r in rows],
                  unresolved=[] if rows else ["没有可核实的课程正文" if online else "用户未启用联网"])
    if trace:artifact["search_trace"]=trace
    return Reply(answer="\n".join(resource_lines(rows,True)),artifact=artifact)


def learning(model,task,history,dispatch):
    from .agents import Reply
    goal=history.get("用户目标",task)
    intent=(dispatch or {}).get("intent","independent")
    old=latest(history)
    share=history.get('补充条件','')
    statement=goal+'\n'+share
    limits=budget(statement,old.get("budget") if old else None)
    solo="_study" in history
    if solo:
        from .solo_schedule import limits_for, guidance, fit
        limits=limits_for(statement,old.get("budget") if old else None)
    review=intent=="review_work" or (not dispatch and want_review(task, standalone=not solo))
    if solo and not old and re.search(r"安排|规划|计划",task) and not re.search("帮我验收|已完成|复验我的",task):
        review=False
    data,short=inputs(history,dispatch,task,reviewing=review)
    for ctx in (data,short):
        if solo and review:ctx["独立复验"]=True
        ctx["补充条件"]=share
        ctx["本次预算"]=limits
        ctx["可用站点组"]=["开发文档","课程与教程","实践示例"]
    compare=intent=="compare_paths" or (not dispatch and bool(re.search("只比|只想比较|仅比较|只算|仅估算",task)))
    online=not re.search("无需联网|不要联网|不联网|不用查课|不查课|不需要资源",statement)
    if not dispatch and course_only(task):
        return course_reply(model,data,short,online)
    stage=dispatch["id"] if dispatch else "single"
    reuse=old and (intent in ("draft_path","finalize_plan","review_work","revise_path")
            or (not dispatch and (review or re.search("改期|缩短|每周改|只剩|重排|延期|时间改|还需|还剩|剩余|周报",task))))
    if solo and old and not review and not passed(old) and not re.search("周报|已用|还需|剩余",task):
        reuse=False
    clarification=None
    if intent=="apply_scope":
        plan=reprice(dispatch["scope_plan"],limits)
    elif reuse:
        plan=reprice(old,limits)
        if not dispatch or intent=="review_work":
            plan=track_effort(plan,goal)
        plan["changes"]=[]
        if old["budget"]!=limits:
            plan["changes"].append(f'更新预算 {old["budget"]["available"]}h → {limits["available"]}h，保留已完成任务的依据。')
    else:
        instructions=guidance(limits) if solo and not compare else DESIGN
        incremental=None
        if "_route_candidates" in history:
            ledger=history.get("协作状态",{})
            active=set(ledger.get("decision_refs",[]))
            items={f["id"]:dict(text=f["quote"],item_id=f["item_id"])
                   for a in ledger.get("artifacts",[]) if a.get("imported") and a["role"]=="个人分析"
                   for f in a["findings"] if f.get("item_id") and f["id"] in active}
            if items:
                incremental=(items,history["_route_candidates"])
                for packet in (data,short):
                    packet["画像条目"]={k:v["text"] for k,v in items.items()}
                instructions+="\n每个方向另给 profile_refs 数组，列出影响任务难度、选题或验收的全部画像条目编号。无法确定时全部列入。自述不作为免修证明。"
        raw=workflow_ask(model,"path.design",instructions,data,short,incremental=incremental)
        plan=normalize(raw,data,limits)
        if solo:
            expected=min(limits["weeks"],6)
            if not compare and (len(selected(plan))!=expected or len(plan["routes"])!=1):
                for ctx in (data,short):
                    ctx["超时草案"]=snapshot(plan)
                raw=workflow_ask(model,"path.design",instructions+f"草案任务数量有误，请只保留 {expected} 个依次执行的核心任务，shared 为空。",data,short)
                plan=normalize(raw,data,limits)
            if not compare:
                from .solo_schedule import allocate
                allocate(plan)
            items=raw.get("deferred",[])
            plan["deferred"]=[clean(x) for x in items if isinstance(x,str) and x.strip()][:6] if isinstance(items,list) else []
            if old:plan["changes"]=[f'已按新目标重新安排。可用时间从 {old["budget"]["available"]:g} 小时调整为 {limits["available"]:g} 小时。']
        clarification=raw.get("clarify")
    if review:
        if not old:
            for d in (data,short):
                d["上次方案"]=snapshot(plan)
        check_work(model,plan,data,short)
    if old and intent in ("revise_path","finalize_plan") and not (dispatch.get("cooperative") and dispatch.get("kind")=="time"):
        data["本轮变更要求"]=task
        short["本轮变更要求"]=task
        change=workflow_ask(model,"path.review", """仅依据已有审核意见、用户补充和旧方案做局部调整。输出 JSON
{"answer":"保留哪些、根据哪个证据修改什么","pick":0,"changes":[{"id":"任务ID","gate":"更可测的验收条件","fail":"补救措施"}],"switch":"方向切换条件"}。
pick 是上次方案的路线序号，从0开始。服从职业最终建议。没有修改就保留已有路线。不得伪造新材料或宣称已验收。不得修改工时或声称已压缩，禁止在验收条件和切换条件写准备周期或预算数字。""",data,short)
        choice=(dispatch or {}).get("align_pick",change.get("pick"))
        if type(choice)==int and choice in range(len(plan["routes"])):
            plan["pick"]=choice
        revised=[]
        switch=clean(change.get('switch'))
        if switch and not re.search(r"\d+\s*(?:小时|[hH]\b|周)",switch):plan["switch"]=switch
        locked={v["task"] for v in plan['reviews'] if v["verdict"]=="材料通过"}
        for edit in change.get("changes") or []:
            if not isinstance(edit,dict): continue
            for t in selected(plan):
                if t["id"]==edit.get("id") and t["id"] not in locked:
                    for k in ("gate","fail"):
                        updated=clean(edit.get(k))
                        if data.get("共享能力证据表") and re.search(r"移出|不计入主线|不再安排|改为备选|从.*删除|调离主线",updated):
                            plan["changes"].append(t["id"]+" 的范围变更需重新排期，本轮不从验收文字中移除任务。")
                            continue
                        if updated and updated!=t[k]:
                            t[k]=updated
                            revised.append(t["id"])
        if old["pick"]!=plan["pick"]:
            plan["summary"]="按最新审查意见调整方向，工时按任务重新核对。"
        plan["changes"].append(("复核后修订验收或补救措施　"+"、".join(dict.fromkeys(revised))+"。" if revised else "沿用原验收条件。")+"任务估时保持不变。")
        for v in plan['reviews']:
            if v['verdict']!='材料通过':
                for t in selected(plan):
                    if t['id']==v['task']: t['fail']=v['next']
    if solo:
        plan["free"]=bool(re.search("不花钱|零付费|零预算|不想花钱|免费|不付费|0元|不买课",statement) or (old or {}).get("free"))
        fit(plan)
    sources=[];trace=None
    need=not compare and not review and online
    scope=getattr(model,'site_settings',{}).get('学习规划',[])
    if scope!=plan.get("scope",[]):
        plan.update(resources=[],resource_sources=[],requested=False)
    if need and not plan.get("requested"):
        plan["requested"]=True
        try:
            rows,manuals=[],[]
            if solo:
                from .study_reference import manual_lookup
                rows,sources,trace=manual_lookup(model,plan)
                manuals=trace["queries"]
            if not rows:
                rows,sources,trace=find_resources(model,plan["queries"],stage)
                if manuals:trace["queries"]=manuals+trace.get("queries",[])
        except (TimeoutError,RuntimeError,ValueError,OSError):
            if not solo:raise
            rows,sources=[],[]
            plan["requested"]=False
        plan['resources']=rows
        plan['resource_sources']=sources
        plan['scope']=scope
    if not sources:
        sources=plan.get('resource_sources',[])
    answer=render(plan,compare)
    if plan.get("changes") and compare:
        answer+="\n"+"\n".join(plan["changes"])
    refs=list(dict.fromkeys(ref for s in plan["skills"]+selected(plan) for ref in s["refs"]))
    base=list((dispatch or {}).get("basis_refs",[]))
    if not base:base=["USER_GOAL"]
    findings=[]
    for r in plan["routes"]:
        c=r["cost"]
        margin=f"超出 {c['shortfall']}h" if c["shortfall"] else "在预算内"
        findings.append(dict(product="L03",statement=f'{r["name"]}，{c["hours"]} 小时，至少 {c["weeks"]} 周，{margin}。{r["risk"]}',
                             state="assumed",evidence_refs=(refs+base)[:10]))
        if (dispatch or {}).get("graph") and history.get("协作状态",{}).get("capabilities"):
            # Only the minute ledger supports this numerical conclusion. Keep role judgements separate.
            findings[-1].update(statement=f'{r["name"]}，{c["hours"]} 小时，至少 {c["weeks"]} 周，{margin}。',evidence_refs=["USER_GOAL"])
            if r.get('risk') and '岗位' in r['risk']:r["risk"]="岗位适用范围以职业顾问最新核验的样本为准。"
    chosen=plan['routes'][plan['pick']]
    findings.append(dict(product="L06",statement=chosen["project"],state="assumed",evidence_refs=base))
    findings.append(dict(product="L08",statement="；".join(t["gate"] for t in selected(plan))[:470],
                         state="assumed",evidence_refs=base))
    for v in plan["reviews"]:
        findings.append(dict(product="L08",statement=v["task"]+" "+v["verdict"]+" "+v["reason"],
                             state="supported" if v["quote"] else "tentative",quote=v["quote"],evidence_refs=[v["ref"]] if v["ref"] else []))
    for r in plan["resources"]:
        findings.append(dict(product="L05",statement=r["chapter"]+" "+r["use"],state="supported",
                             quote=r["quote"],evidence_refs=[r["id"]]))
    gaps=["指定站点内未获得可核实的课程资源"] if need and not plan["resources"] else []
    artifact=dict(status="partial" if gaps else "done",findings=findings,learning=plan,
                  products=["L01","L02","L03","L07"] if compare else [k for k in CODES if k!="L05" or plan.get("resources")],
                  changes=plan.get("changes",[]),unresolved=gaps,sources=sources,clarify=clarification)
    if (dispatch or {}).get("cooperative"):
        first=selected(plan)[0]
        b=plan["budget"]
        cost=chosen["cost"]
        artifact["brief"]=("先从"+first["name"]+"开始，"+first["output"].rstrip("。")+"。" if not old else
                           f"新的预算是{b['available']:g}小时。")
        artifact["brief"]+=f"按{chosen['name']}这条路线，净任务{cost['net_minutes']/60:g}小时，加上{cost['buffer_minutes']/60:g}小时缓冲。"
        if cost['shortfall']:artifact["brief"]+=f"还需要缩减{cost['shortfall']:g}小时，延期项见周表。"
    if trace: artifact["search_trace"]=trace
    return Reply(answer=answer,artifact=artifact)
