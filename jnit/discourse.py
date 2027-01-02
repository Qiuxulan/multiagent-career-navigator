"""Conversation intents and evidence-bound peer exchanges. No model reasoning is logged."""
import re
from .proof import P,J,I,L
from .agents import Reply
from .context_budget import workflow_ask
from .publication import FINAL
from .deliverables import clean
from .capabilities import live,upgrade

DISCUSS=r"听.{0,10}(不同|各自|大家|顾问|讨论|判断|各位|你们)|你们.{0,9}(都说|聊聊|各自|讨论|分别说|怎么看)|讨论一下|展开讨论|再讨论|请.{0,5}讨论|各抒己见|交换意见|各位.{0,4}(说|谈|看)"
HORIZON=r"长远|长期|未来.{0,8}年|以后.{0,8}发展|职业发展空间|发展前景|成长空间"
RETRO=r"从最开始到现在|最初.{0,12}现在|判断.{0,8}(发生|哪些|什么).{0,5}变|回看.{0,8}(变化|过程)|哪些决定.{0,14}偏好|之前.{0,10}(意见|分歧|改变|判断)|改判|回顾|谁.{0,5}(反对|改变|不同意)|为什么.{0,10}(最后|会推荐|改了|改变)|后来.{0,12}(补充|修订)"
EXPLORE=r"也放进来.{0,6}(比较|对比)|(?:加上|加入|新增|再加|也纳入).{0,18}(方向|比较|对比|备选)|考虑.{0,6}(转去|转做|转向|改做|转到|换成|换到)|如果.{0,12}(转去|转做|改做|换方向)|试试.{0,8}(分析|实习|岗位|算法)|看看.{0,10}(方向|实习)怎么样|加.{0,4}方向.{0,4}比较"
CODE=r"代码|函数|[Rr][Aa][Gg]|重排模型|检索.{0,6}重排|单测|脚本|实现文件|测试日志"
DIG=r"查|翻|找|读|检查|看一下|看看|定位|核实|给我看|搜|核对|材料都在|在文件夹|具体实现"
ALL=r"你们各自|每位|四(个|位|方)|全员|每个顾问|每个人|都说|全部顾问"
LIMITS=r"先别改|不用改|暂时不改|假如|假设|试算|要是|如果"
def detect(text,target=""):
    if re.search(RETRO,text) and not re.search("我想听|再讨论|请你们讨论",text):
        return "history",target or J
    if re.search(EXPLORE,text) and not re.search("决定|确定改|正式转|改为主攻",text):
        return "explore",J
    if re.search("找.{0,12}(案例|实例|招聘|岗位)|具体.{0,4}(招聘岗位|JD)|实际落地|官网.{0,7}(查|搜|找)|重新联网|联网.{0,6}(查|搜|找)",text,re.I) and not re.search("不用|无需|不必|不要|别搜",text):
        if target in (J,I):return "lookup",target
        if not target:return "lookup",I if re.search("行业|企业案例|落地|业务场景",text) else J
    if re.search(DISCUSS,text) and re.search("你们各自|听听你们|大家一起|四位|每位",text) and not re.search("别讨论|不用讨论|不要讨论|先不考虑|排除",text):return "discussion",target or P
    if re.search(HORIZON,text) and not re.search("正式改|换方向|决定",text):
        return "horizon",target or I
    if re.search("先不考虑|暂不考虑|不要考虑|排除|忽略|先不看|暂不|不再使用|找不到|不要再问|停止|恢复|不参与|分工不明|别再问|暂时不|不要用",text):return None
    if re.search(CODE,text) and re.search(DIG,text) and not re.search("github|提交记录|提交哈希",text,re.I):
        return "lookup",P
    if re.search("评估|评测|分工|贡献",text) and re.search("在文件夹|材料都在|评测由本人",text):
        return "lookup",P
    if re.search(DISCUSS,text) and not re.search("不用讨论|不要讨论|别讨论|不同意见吗|之前有没有",text):
        return "discussion",target or P
    if re.search("决定转去|正式转到|改为投|确定转向|主攻.{1,12}岗位",text):
        return "direction",J

def neutral(name):
    name=re.sub(r"[（(]([^()（）]*?)[，,、](?:优先|主线|首选)[）)]",r"（\1）",name)
    name=re.sub(r"[（(](?:备选|主线)[，,、][^()（）]*[）)]","",name)
    return re.sub(r"[（(](?:优先|首选|主选|首推|主线|主攻|主推|备选|备择|次选|备线)[）)]|(?:方向)?路线$|方向$","",name).strip()

def actor_order(kind,ev):
    target=ev.get("target")
    if kind=="explore":return [I,J,P,L] if "horizon" in ev.get("intents",[]) else [P,L]
    roles=[I,J,P] if kind=="horizon" else [P,J,L]
    if re.search(ALL,ev['text']):roles=[P,J,I,L]
    if re.search("行业|业务场景",ev["text"]) and I not in roles:roles.insert(1,I)
    lead=target or (ev.get("owner") if kind=="discussion" else None)
    return list(dict.fromkeys(([lead] if lead else [])+roles))

def extra_plan(ev):
    k=ev['kind']
    if k=="lookup" and "discussion" in ev.get("intents",[]):
        from .live import targets
        return [targets(k,ev["owner"],False)[0],(ev["owner"],"exchange")]
    if k=="history":return [(ev["owner"],"history")]
    if k in ("discussion","horizon","explore"):
        # Only the first speaker is selected here. Replies depend on the actual outcome.
        chain=[]
        if k=="explore":
            probes=ev.get("routing",{}).get("model_candidate",{}).get("probes",[])
            for probe in probes:
                role=probe["owner"]
                chain.append((role,"compare_roles" if role==J else "compare_industries"))
            if not chain:
                # No informed decomposition. Preserve the user's request with a single owner.
                role=ev.get("target") or (I if "horizon" in ev.get("intents",[]) else J)
                if role in (J,I):chain.append((role,"compare_roles" if role==J else "compare_industries"))
        return chain+[(actor_order(k,ev)[0],"exchange")]
    return None

def make_task(c,origin,role,question,key,kind,roles,ev=None,why=""):
    from .dialog import short_id
    ident="D"+short_id()
    refs=[origin['id']] if origin else ["USER_GOAL"]
    t=dict(id=ident,role=role,op="exchange",intent="feedback_respond",kind=kind,topic_key=key,forum_roles=roles,
           question=question,reason=why or "核对另一位顾问提出的取舍",trigger="new_finding",
           origin=refs[0],basis_refs=refs,depends_on=[],priority=2,status="pending",expected_output="回应具体依据，说明选择或保留条件")
    if ev:t.update(event=ev)
    c.tasks[ident]=t
    return t

def respond_next(c,task,a):
    forum=a.get("forum")
    if not forum:return
    key=forum["key"]
    heard={v["role"] for v in c.artifacts if v.get("forum",{}).get("key")==key}
    remaining=[k for k in task["forum_roles"] if k not in heard]
    if not remaining:return
    invited=forum.get("invite") in remaining and bool(str(forum.get("ask") or "").strip())
    if not invited and getattr(c,"mode","")=="dynamic" and not re.search(ALL,task["question"]):
        return
    role=forum.get("invite") if invited else remaining[0]
    reason=forum.get("ask") if role==forum.get('invite') else ""
    why=reason or {"horizon":"从长期技能迁移和业务场景回应前一判断","explore":"保留原方案，说明增选方向的试做办法"}.get(task["kind"],"检查上一条建议的依据和实际代价")
    nxt=make_task(c,a,role,task["question"],key,task["kind"],task["forum_roles"],task.get('event'),why)
    nxt.update(intents=task.get("intents",[]),focus=task.get("focus",""))
    # A concrete missing skill requested by another speaker can cause one bounded probe.
    if reason and getattr(c,"mode","")=="dynamic" and forum.get("probe"):
        peer_probe(c,nxt,reason,forum["probe"])
    c.proposals.append(dict(origin=a["id"],status="入队",proposal=dict(intent="feedback_respond",target=role,question=why,reason=why,basis_refs=[a['id']])))

def peer_probe(c,nxt,reason,assessment=None):
    role=nxt["role"]
    if role not in (P,J,I):return
    if assessment is not None:
        if not isinstance(assessment,dict) or assessment.get("access")!="now":return
        if not all(isinstance(assessment.get(k),str) and assessment[k].strip() for k in ("source","effect")):return
    elif not re.search("查|核|检索|确认|找|验证",reason):return
    if any(t.get("topic_key")==nxt.get("topic_key") and t.get("peer_probe") for t in c.tasks.values()):return
    words=re.findall(r"(?i)(?<![a-z0-9_])(?:sql\s*性能优化|sql|python|etl|rag|ndcg|redis|java|docker|pytest|excel|hive)(?![a-z0-9_])|幂等|接口测试|重排|退款|去重|召回率|数据清洗|自动化测试",reason)
    if assessment:
        words=[assessment["source"].strip()[:115]]
    if not words:return
    previous=[a for a in c.artifacts if a["role"]==role and (role==P or (not a.get("branch") if nxt["kind"]!="explore" else a.get("event")==nxt.get("event")))]
    if nxt.get("event") and any(a.get("event")==nxt["event"] and (a.get("search_trace") or a["intent"]=="feedback_verify_skill") for a in previous):return
    known=" ".join(f.get("quote","") or "" for a in previous for f in a["findings"] if f.get("state")=="supported")
    missing=next((w for w in words if w.casefold() not in known.casefold()),None)
    if not missing:return
    from .dialog import short_id
    op={P:"verify_skill",J:"verify_job_evidence",I:"verify_premise"}[role]
    ident="D"+short_id()
    probe=dict(nxt,id=ident,op=op,intent="feedback_"+op,peer_probe=True,
               question="请核查"+missing+"的原始依据。"+nxt["question"][:330],
               reason="上一位顾问提出的"+missing+"缺少直接引文，先补查再回应",priority=1)
    if not nxt.get("event"):
        # Autonomous probes use the regular business executor, without a fake user event.
        probe.update(intent=op, question="请核查"+missing+"的原始依据。"+reason[:180])
    if assessment:
        probe.update(reason=assessment["effect"][:160],probe_value=assessment)
    c.tasks[ident]=probe
    nxt["depends_on"]=[ident]

def retrospective(h):
    from .council import FINAL
    arts=[a for a in h['协作状态']['artifacts'] if a['intent'] in FINAL and a.get('council')]
    if not arts:return Reply("还没有形成共同建议，我会在形成结论后保留采用依据。",artifact=dict(status="done",findings=[]))
    lines=[];last=None;refs=[];dissent=[]
    for a in arts:
        c=a['council'];name=c['chosen']
        votes={o["role"]:c["options"][o["pick"]] for o in c['opinions'] if type(o.get("pick"))==int}
        if len(set(votes.values()))>1:
            dissent.append("、".join(k+"倾向"+neutral(v) for k,v in votes.items()))
        if not last:lines.append("起初优先考虑"+neutral(name)+"。")
        elif neutral(last)!=neutral(name):
            if c.get("preferred") is not None:
                lines.append("你明确了投递意向后，行动主线改为"+neutral(name)+"。")
            else:lines.append("后来建议更新为"+neutral(name)+"。")
        last=name
        if a['findings'] and a['findings'][0]['id'] in h["协作状态"]["decision_refs"]:refs.append(a['findings'][0]['id'])
    latest=arts[-1]["council"]
    if latest.get("preferred") is not None:
        lines.append("当前投递顺序采纳了你的明确偏好。")
    if len(arts)>1 and len({neutral(a["council"]["chosen"]) for a in arts})==1:
        lines.append("历次正式建议的主方向一致，期间更新了依据或执行条件。")
    if len(arts)>1 and any(a.get('intent')=='feedback_revise_profile' for a in h["协作状态"]["artifacts"]):
        lines.append("你补充的分工用于区分个人工作与项目成果。")
    lines.append(("有过不同建议。"+dissent[-1]+"。") if dissent else "历次有记录的合议中，顾问之间没有投出相反意见。")
    p=next((v["learning"] for v in reversed(h["协作状态"]["artifacts"]) if v.get("learning",{}).get("routes")),None)
    if p:
        r=p["routes"][p["pick"]];cap=p["budget"]["available"]
        lines.append(f"现在可用{cap:g}小时，"+(f"完整方案还差{r['cost']['shortfall']:g}小时，先交付缩减版。" if r["cost"]["shortfall"] else "完整方案在预算内。"))
    s="".join(lines)
    return Reply(s,artifact=dict(status="done",message=s,brief=s,retrospective=True,
            findings=[dict(statement=s,state="assumed",evidence_refs=refs)] if refs else []))

def budget_safe_text(text, budget):
    """Drop only infeasible allocations, keeping the advisor's own evidence and pick."""
    return "".join(part for part in re.split(r"(?<=[。！？；])", text)
                   if not work_limit(part, budget)).strip("，； ")

def work_limit(line, budget):
    """Check related allocations against both the period and the weekly cap."""
    if not budget:return False
    for part in re.split(r"[。！？；]",line):
        length=re.search(r"([一二两三四五六七八九十]|\d+)\s*周",part)
        hours=[float(n) for n in re.findall(r"(\d+(?:\.\d+)?)\s*(?:个)?小时",part)]
        if not hours or re.search("完整|原计划|还差|至少需要|预算不足",part):continue
        cap=budget["available"]
        if length:
            n=length[1]
            weeks=int(n) if n.isdigit() else ("一二三四五六七八九十".index(n.replace("两","二"))+1)
            cap=min(cap,weeks*budget["weekly"])
        if "每周" in part and re.search(r"每周.{0,4}\d+(?:\.\d+)?小时",part):
            weekly = re.search(r"每周.{0,4}?(\d+(?:\.\d+)?)小时",part)
            if weekly and float(weekly[1])>budget["weekly"]:return True
            if weekly and length and re.search(r"共|合计|总计",part):
                if max(hours)>cap+0.001:return True
                continue
            cap=budget['weekly']
        if ("各" in part and len(hours)==1):hours*=2
        if ("共" in part or "总计" in part or "合计" in part) and not length:hours=[max(hours)]
        if sum(hours)>cap+0.001:return True
    return False

def trial_copy(direction,hours,topic):
    """Keep exploratory work explicitly outside the user's committed schedule."""
    if re.search('数据分析|数据运营|看板|报表|经营分析',topic):
        return f"把数据分析当作另一种选择，单独按{hours:g}小时试算。先用一份脱敏样表做看板，写清指标口径并追查一个异常。能用原表复算，才算完成。原来的{direction}计划先保留。"
    return f"按同样的{hours:g}小时单独试算。选新岗位的一项日常任务，交一份能复现的样例，再比较两份作品。原来的{direction}计划先保留。"

def exchange(model,t,h):
    from .council import active_rows,routes
    state=h["协作状态"];arts=state["artifacts"];k=t["role"]
    plan,prior,rows=active_rows(h)
    opts=routes(plan) if plan else []
    usable=set(state["decision_refs"])
    key=t["topic_key"]
    heard=[v for v in arts if v.get("forum",{}).get("key")==key]
    latest=heard[-1] if heard else None
    evidence={a:b for role in (k,P,J,I,L) for a,b in rows[role][:4]}
    prompt_refs={role:rows[role][:3] for role in (P,J,I,L)}
    for role in (P,J):
        # Cover both alternatives even if the first three quotations are from one vacancy.
        for pattern in (r"大模型|智能体|RAG|LLM",r"推荐|召回|排序"):
            hit=next((pair for pair in rows[role] if re.search(pattern,pair[1],re.I)),None)
            if hit and hit not in prompt_refs[role]:prompt_refs[role].append(hit)
        evidence.update(prompt_refs[role])
    if t.get("kind")=="explore":
        for v in arts:
            if v.get("event")==t.get("event") and v.get("branch"):
                branch=[[f["id"],f["statement"][:110]] for f in v['findings'] if f['id'] in usable and f['state']=="supported" and f.get('quote')][:4]
                prompt_refs[v["role"]]=branch
                evidence.update(branch)
    # Reserve space for direct evidence from the current speaker. Avoid re-using
    # the exact same three third-party excerpts in each consecutive reply.
    used={r for v in heard for r in v["forum"]["refs"]}
    supported={f["id"] for a in arts for f in a.get("findings",[]) if f.get("state")=="supported"}
    for role,items in prompt_refs.items():
        items.sort(key=lambda item:(item[0] not in supported,item[0] in used))
        prompt_refs[role]=items[:4 if role==k else 2]
    evidence={r:s for items in prompt_refs.values() for r,s in items}
    rem=[r for r in t["forum_roles"] if r!=k and not any(a['role']==r for a in heard)]
    brief={P:"从项目材料选具体例子，团队成果不可归到个人。",J:"说明岗位样本实际要求，不能概括所有岗位。",I:"比较长期可迁移能力和真实业务场景，不预测招聘增长。",L:"选择可交付的一件小作品，具体说明舍弃什么和怎样验收。"}[k]
    mode={"horizon":"讨论未来两三年的长期潜力，独立于本月工时。","explore":"探索第三个方向，先评估已有经验如何迁移及低成本的试做办法。不要替用户更换正式目标。","discussion":"回应用户的取舍，提出可验证的理由，不因用户喜欢某项就断言最适合。"}.get(t['kind'],"比较两条准备路线。")
    data=dict(用户问题=t["question"][:360],议题=mode,角色=k,本轮重点=t.get("reason","")[:110],依据=prompt_refs,
              方案=[(x['index'],neutral(x['name']),x['hours'])for x in opts],可用小时=opts[0]["available"] if opts else None,
              前一位=[latest["role"],latest["speaker_text"][-108:]] if latest else None,可邀请=rem,
              目标=h["用户目标"][:170])
    budget=plan.get('learning',{}).get('budget') if plan else None
    if budget:data.update(周数=budget["weeks"],每周上限=budget["weekly"])
    if t['kind']=="explore":
        data['方案']=[] # the main programme is frozen, this is an independent alternative
        data['原计划不动']=prior.get('council',{}).get("chosen","")
        if "horizon" in t.get("intents",[]):data["议题"]+="同时解释未来两三年的技能迁移条件，区分长期潜力与近期可交付性。"
        data["议题"]+="只讨论新方向的试做，勿删课或重排已有任务。不将测试定义误说成已执行。"
    system=f"""你是群聊中的{k}。{brief} 用口语给用户两三句具体的中文建议，约65至120字。
有前一位时只接住一个具体判断，用你自己的一项新证据推进。禁止复述上句或“我同意、前一位、刚才说”开场。个人只说可展示的项目动作，职业给一个岗位原句，行业只谈具体企业案例，学习只说如何验收、删减什么。不要编造争论，别复述任务，不要喊其他人名字或输出编号。只使用给定事实，建议与事实分开。
每个岗位仅代表该样本，用“项目里”描述证据，避免“你有经验、你做过、你之前负责”。讨论职业潜力时只谈能力迁移，不预测市场前景。项目文件不证明个人实现。用户要求取舍时，直接说你选的方向和一条可核验理由。只在改变取舍时请其他人补查。避免重新分配工时，用单独一句说明预算。不能声称测试已运行或保证录用。
交流可以只请对方回应，不强求查资料。只有可获得的新证据将改变判断时附 probe 对象，填 access 为 now、source 为新的具体取证对象、effect 为如何改变取舍，否则 probe 填 null。
返回JSON {{"say":"对话","refs":["依据里的编号"],"pick":0,"invite":"可邀请中的一位","ask":"需要对方核实的具体取舍"}}。pick为方案序号，无明确倾向填null。只引用实际依据，优先自己的材料。"""
    value=workflow_ask(model,"forum."+k,system,data,dict(data,依据={kk:v[:1] for kk,v in prompt_refs.items()}))
    refs=list(dict.fromkeys(r for r in value.get("refs")or [] if isinstance(r,str) and r in evidence and r in usable))[:4]
    s=re.sub(r"(?:[（【\[]\s*)?A\d+F(?:\d+Q?|cost)(?:[）】\]])?","",clean(value.get("say")))[:330]
    s=re.sub(r"^(?:我(?:是)?(?:个人分析|学习规划|职业匹配|行业分析)|个人分析|学习规划|职业匹配|行业分析)[：:， ]+","",s)
    s=re.sub(r"你(?:现有的|之前的|已有的)?(.{0,16}?)(?:经验|实践经历)(?=可以|能|其实|有助于)",r"项目中涉及的\1方法",s)
    s=re.sub(r"[^。！？]*?(?:持续吃香|必然增长|一定会增长|肯定会火)[^。！？]*[。！？]?", "",s)
    s=re.sub(r"^(?:我?同意.{0,25}?[，。]|这点我同意[，。])(?=.{32})","",s)
    s=re.sub(r'^(?:但是|不过|但)(?=[\u4e00-\u9fff])','',s) if latest else s
    if latest:
        from difflib import SequenceMatcher
        parts=re.split(r'(?<=[。！？；])',s)
        last=latest['speaker_text']
        kept=[part for part in parts if max((m.size for m in SequenceMatcher(None,part,last,autojunk=False).get_matching_blocks()),default=0)<max(len(part)*.56,12)]
        if len(''.join(kept))>=25:s=''.join(kept)
    limited=work_limit(s,budget)
    if limited and budget and t["kind"]!="explore":
        s=budget_safe_text(s,budget)
        if len(s)<12 or (latest and s==latest.get("speaker_text")):
            s=""
    if t["kind"]=="explore" and budget and (limited or re.search("删掉|砍|腾出|缩减原|改主线|已[经]?用.*验证了|已通过|只断言|现有测试数据|测试通过",s)):
        name=neutral(prior.get("council",{}).get("chosen","当前方向"))
        keys=[r for r,_ in prompt_refs[J] if r in usable][:1]
        if k==L:
            s=trial_copy(name,budget['available'],t['question'])
            refs=keys+[r for r,_ in prompt_refs[L] if r in usable][:1]
        else:
            refs=keys
            s=("岗位里有一项可以用来试做的工作。"+evidence[keys[0]].strip("。")+"。建议用一份脱敏样本做一次对照，代码里的测试定义和实际运行结果分开记录。") if keys else ""
        value={}
    if not s or not refs or upgrade(s) or re.search("你(已经|独立|亲自|已掌握)|保证录用|测试全(部)?通过",s):
        # Request a better sourced explanation rather than publishing a fabricated one.
        refs=[a for a,b in prompt_refs[k] if a in usable and (k==L or a in supported)][:1]
        quote=evidence.get(refs[0],"").split(" · ")[-1] if refs else ""
        s=({P:"项目材料显示，",J:"招聘原文里有一条具体要求，",I:"业务资料提到，",L:"按当前排期，"}[k]+quote.strip("。")+"。" if quote else "还缺一条能支持这个判断的直接依据。")
        s+={P:"建议先展示能复现的部分。",J:"建议先按这条岗位的要求做一次演示。",I:"可以把这个业务场景作为作品的测试题。",L:"先把可用时间留给一项能独立演示的任务。"}[k]
        value={}
    prev=latest["id"] if latest else None
    pick=value.get("pick")
    if type(pick)!=int or pick not in range(len(opts)):pick=None
    other=value.get("invite")
    f=dict(key=key,reply_to=prev,refs=refs,pick=pick,invite=other if other in rem else None,
           probe=value.get("probe") if isinstance(value.get("probe"),dict) else {},
           ask=clean(value.get("ask"))[:112],topic=t["kind"],fresh=bool(value),fallback=not bool(value),budget_filtered=limited)
    linked=refs+([latest["findings"][0]["id"]] if latest and latest['findings'] and latest["findings"][0]['id'] in usable else [])
    return Reply(s,artifact=dict(status="done",forum=f,brief=s,message=s,
             findings=[dict(statement=s,evidence_refs=linked,state="assumed")] if refs else []))
