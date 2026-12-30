"""Build a short public reply from the approved turn. Never alter the evidence ledger."""
import re
from .deliverables import clean, _REF

P,J,I,L="个人分析","职业匹配","行业分析","学习规划"

def plain(s):
    s=clean(s)
    s=re.sub(r"[(（][^()（）]{0,8}A\d+F(?:cost|\d+)[A-Za-z0-9、 ,，/和与]*[）)]", "",s)
    s=_REF.sub("",s)
    s=re.sub(r"^(?:(?:原有判断已调整|本轮核查显示|核查结果|本轮结论|用户自述（尚未独立验证）|保留|修订|本轮复核|初步判断|结论|验收方式|主选方向|改选触发条件|本轮核查|行业样本)[：:。\s]*|[\s·*#])+", "",s)
    s=re.sub(r"[（(][、 ，/]*[)）]", "",s)
    s=re.sub(r"(?:用户自述|据用户自述|本人自述)(?:自己)?","你提到",s)
    s=s.replace("用户的","你的").replace("用户在","你在").replace("按用户要求","按你的意思").replace("用户","你")
    s=s.replace("；","。").replace("本轮","这次").replace("本人完成仅为自述","目前只有你对分工的说明").replace("本人实现证据缺","还没看到能确认是你实现的材料")
    s=re.sub(r"[，,、 ]+[）)]","）",s)
    s=s.replace("本人全部完成","你自己完成").replace("全部由本人完成","全是你自己做的").replace("个人侧有你提到本人完成","你提到自己做了").replace("岗位准入样本为","我查了").replace("关键能力差距是","还需要确认的是").replace("本次核查显示","我看下来").replace("主选依据强度下调","现在还不适合下定论")
    s=re.sub(r"[ \t\u3000]+"," ",s).strip(" ，,：:")
    return s

def short(text,limit=150):
    text=plain(text)
    if len(text)<=limit:return text
    cut=max(text.rfind(p,0,limit) for p in "。？！")
    return text[:cut+1] if cut>=16 else "这条判断需要结合原文里的条件来看，我把细节放在下面的卡片里了。"

def conversation(turn):
    """Public summaries are the sole text input. History, source bodies and private notes stay out."""
    m=turn.get("message") or {}
    if not m:return ""
    d=turn.get("dispatch") or {}
    role=m['role']
    intent=m['intent']
    data=m['data']
    rows=m['findings']
    fallback=short(m.get('summary',''))
    if not rows and not data.get("routes"):
        if "替代" in fallback:return "这点后来有了新材料，请看后面的更新。"
        if "归属" in fallback:return "这部分是谁做的还没核实，我先不把它算成你的个人成果。"
        return fallback
    def claim(i):
        return plain(rows[i]["claim"]) if i<len(rows) else ""
    main=claim(0)
    if intent=="feedback_respond":return fallback
    if intent=="feedback_boundary":
        if d.get("kind")=="exclude" and d.get("topic"):
            name=plain(d["topic"])
            return short(f"好，{name}这个项目先放一边，代码和分工我就不追问了。比较岗位时还会保留这个方向。")
        return fallback
    if intent=="feedback_confirm":
        line=re.search(r"(\d+(?:\.\d+)?)\s*周[、，, ]*每周\s*(\d+(?:\.\d+)?)\s*小时[，, ]*(?:可用|共)\s*(\d+(?:\.\d+)?)\s*小时",fallback)
        if line:
            w,h,total=line.groups()
            return f"好，那就按每周 {h} 小时来排。{w} 周一共 {total} 小时，我会把练习和复盘都算进去。"
        return fallback
    if intent=="verify_claim":
        if not main:return fallback
        if rows[0].get("grade")=="待核实":return short("这点我还没查实。"+main)
        if "仅证明" in main or "计划验收标准" in main:return "这里说的是以后练习要达到的标准。现在还不能说你已经通过了。"
        return short("我又核对了一下。"+main)
    if role==P and main:
        if intent=="feedback_revise_profile" and (rows[0]["grade"]=="自述" or main.startswith("你提到")):
            line=re.sub("^(?:你提到)+","",main).strip(" 。")
            return short(f"你说{line}，我记下了。现阶段我会把你的分工说明和能核实的实现分开看。")
        if rows[0]["grade"]=="自述":return short("你在材料里提到，"+main.removeprefix("你提到").rstrip("。")+"。这部分还需要实际作品佐证。")
        if re.search("课程|作业|任务书",main) and re.search("要求|设计并实现",main):
            return short(main.rstrip("。")+"。我想再看看你交的代码或报告，光看题目还不知道你做到了哪一步。")
        if intent=="verify_skill":
            detail=next((s for s in m["limitations"] if re.search("未见|未找到|不清|无法|缺少|未能|尚无|待核",s) and "替代" not in s),"")
            if detail and re.search("口播稿|答辩稿",detail) and "评估" in detail and "分工" in detail:
                return "我翻到答辩稿了，里面提到你负责评估。具体哪些代码是你写的，还得再看看分工或提交记录。"
            return short("我接着查了材料。"+main.rstrip("。")+"。"+plain(detail))
        return fallback
    if role==L and data.get("routes"):
        b=data.get("budget") or {}
        name=data.get("chosen","")
        chosen=next((r for r in data["routes"] if r["name"]==name),None)
        if not chosen or not b or data.get("checks"):return fallback
        first=next(iter(data.get("tasks",[])),{})
        if intent=="feedback_apply_scope":
            if d.get("kind")=="exclude" and d.get("topic"):
                return short(f"练习也跟着改了。先不拿{plain(d['topic'])}的旧项目做验收。"+("第一步先做"+first["name"]+"。" if first.get("name") else ""))
            return fallback
        if intent=="draft_path" and first.get("name"):
            output=plain(first.get("output","")).rstrip("。")
            return short("可以先从"+first["name"]+"开始。"+("做完留下"+output+"。" if output else "")+("参考资料我放在计划里了。" if data.get("resources") else ""))
        if set(b.get("confirmed",[]))>={"weekly","weeks"}:
            head="我按"+name+"这条路线算了一遍，预计要 "+f'{chosen["hours"]:g}'+" 小时。"
            if chosen["shortfall"]:return short(head+f'比你能安排的时间多 {chosen["shortfall"]:g} 小时，得把一部分练习往后挪。')
            return short(head+f'按你给的 {b["available"]:g} 小时，时间够用。')
    if role==J and main and intent in ("feedback_impact","finalize_recommendation","revise_candidates"):
        if re.search("暂不排序|不分主次",main):
            if re.search("暂不纳入|搁置|排除|不计入",main):
                return "先不排第一、第二。你说先放下的项目已经不计入这次比较了，少一份材料也不能说明你更适合另一个方向。"
            if re.search("个人贡献|自述|分工",main):
                return "我想先把两个方向都留着。现在还分不清哪些部分是你独立做的，先试做一项，再拿结果来比会更有把握。"
        named=re.match(r"主选([^、，。；]+)[，、]备选([^，。：、]+)",main)
        if named and re.search("分工|自述|个人贡献|材料记录|你提到",main):
            return short(f"我倾向先试{named[1]}，{named[2]}也先留着。具体分工还得核对，结果出来后我们再看要不要换顺序。")
        return short(main,112)
    if role==I and re.search("人工选品|手动选品",fallback) and "推荐" in fallback and "算法" in fallback:
        return "我查到一个容易混淆的地方。有些产品写着“推荐”，其实是客服在挑商品。拿它来判断算法岗位的需求就不合适了。"
    return fallback

def publish_line(turn):
    """An optional UI line, separate from the report and from model history."""
    try:
        art=turn.get("artifact") or {}
        review=art.get("peer_review") or {}
        if review.get("mode")=="C" and review.get("raised") and art.get("findings") and art["findings"][0].get("quarantined"):
            turn["chat_text"]="这点我想先核对一下，确认后再给你建议。"
            return
        line=conversation(turn)
        # Keep the message free of technical IDs, account details and file paths.
        delta=turn.get("evidence_delta") or {}
        challenge=next((q for q in delta.get("issues",[]) if q.get("id") in delta.get("raised",[])
                    and turn.get("role") in q.get("origins",[]) and q.get("reason")),None)
        message=turn.get("message",{})
        if challenge:
            why=short(challenge['reason'],100)
            if "README" in why and "预期" in why and re.search("运行记录|测试结果",why):
                why="README 里写的是预期效果。有没有实际跑过的记录？这会影响我们判断哪些练习可以跳过。"
            if why and not why.startswith("这条判断需要"):
                line="有一点我想再核对一下。"+why
        elif line and len(line)<105 and not line.endswith(("？","?")):
            next_task=turn.get("next_dispatch") or {}
            handoff={"verify_skill":"个人顾问能再帮我翻一下相关的代码和报告吗？",
                     "check_requirements":"职业顾问能对照一下岗位原文吗？",
                     "verify_premise":"行业顾问能找个真实的应用案例核对一下吗？",
                     "draft_path":"学习顾问能帮忙看看，先做哪一步最合适？"}
            if (next_task.get("origin")==turn.get("artifact",{}).get("id") and next_task.get("origin")
                    and next_task.get("role")!=turn.get("role") and next_task.get("intent") in handoff
                    and message.get("status")!="blocked"):
                line=line.rstrip("。")+"。"+handoff[next_task["intent"]]
        if line:turn["chat_text"]=clean(line)
        else:turn.pop("chat_text",None)
    except (TypeError,KeyError,IndexError,ValueError,AttributeError):
        turn.pop("chat_text",None)
