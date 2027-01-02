"""Bind report action items to current evidence, source URLs and the minute ledger."""
import re
from .deliverables import link
from .job_stage import label,listing
from .model import mask_contacts

PAGES={
    "group":["方向建议与近期行动","个人能力与代表性项目","岗位选择与匹配理由","行业发展与技术变革",
             "实践项目与投入安排","课程选读与项目练习","作品验收与面试展示","后续发展与调整条件"],
    "职业匹配":["职业选择与准备重点","岗位选择与匹配理由","任职条件与能力对照","投递材料与准备顺序"],
    "学习规划":["学习目标与能力重点","实践项目与投入安排","课程选读与项目练习","作品验收与面试展示"],
}
JOB="岗位选择与匹配理由"
BUDGET="实践项目与投入安排"
GUIDE="课程选读与项目练习"


def clean(value):
    return mask_contacts(re.sub(r"<[^>]*>|https?://\S+","",str(value or ""))).strip()


def positions(turns,by_role,user_text=""):
    from .job_audit import graduation,graduation_check
    # A target cohort in a search request is not evidence of the applicant's graduation.
    stated=[graduation(v) for v in re.split("[，。；！？\\n]",user_text)
            if re.search("我(?:是|属于|预计|将于|会在|的毕业时间)|本人(?:是|预计)|预计.{0,12}毕业",v)
            and not re.search("如果|假如|假设|计划读研|想看|想找|查找|假定",v)]
    have=next((v for v in reversed(stated) if v and not v.get("preferred")),None)
    allowed={f["id"] for f in by_role.get("职业匹配",[])}
    pool={}
    for turn in reversed(turns):
        a=turn["artifact"]
        if turn["role"]!="职业匹配" or a.get("branch"):continue
        audited={j["id"]:j for j in a.get("independent",{}).get("jobs",[]) if isinstance(j,dict)}
        for source in (a.get("sources") or [])+[j for j in audited.values() if not j.get("url")]:
            sid=source.get("id")
            job=audited.get(sid,{})
            if not job and not str(source.get("product","")).startswith("J"):continue
            if job.get("closure") or job.get("validity") in ("已过期","已结束","已下线"):continue
            url=link(source.get("url"))
            if not url and not job:continue
            if listing(url or "") or source.get("closure") or source.get("validity") in ("已过期","已结束","尚未开始"):continue
            title=" · ".join(filter(None,[job.get("company"),job.get("name")])) or source.get("title","")
            if re.search(r"岗位职责[】_]|工作内容[】_]|岗位职责大全|职位百科|薪资行情|岗位职责及任职要求大全",title):continue
            if not title or re.fullmatch(r"岗位详情|职位详情|招聘首页|.*招聘官网.*|.{1,24}招聘[-—_].{1,24}官方招聘网站",title):continue
            body=source.get("text","")
            if re.search(r"已下线|招聘已结束|停止招聘|已停止投递|职位已关闭",title+body[:220]):continue
            claims=[]
            for i,f in enumerate(a.get("findings",[])):
                ref=f.get("id") or "T%dF%d"%(turn["turn"],i+1)
                if ref in allowed and sid in f.get("evidence_refs",[]) and (job or f.get("quote")):
                    claims.append(ref)
            if not claims:continue
            stage=job.get("stage") or source.get("stage") or label(title,body,url)
            status=job.get("status") or "岗位参考"
            if job.get("origin_pending") and status!="仅参考":status="投递前核实原页"
            checks=job.get("conflicts") or job.get("checks") or []
            if not job and source.get("verification"):
                status="原页已核，资格待核" if source.get("origin_verified") else "岗位参考"
                checks=[source["verification"]+"。"+str(source.get("validity","有效期未知"))+"，投递前核对届别、到岗与申请入口"]

            if not job and source.get("requirements"):
                fields=source["requirements"]
                cohort=fields.get("cohort") or {}
                job=dict(cohort=cohort.get("label") or cohort.get("window",""),
                         require="、".join(v for v in (fields.get("degree"),fields.get("attendance")) if v))
                if source.get("origin_verified"):
                    hard,missing=[],[]
                    if have:graduation_check(dict(graduation=cohort),dict(graduation=have),hard,missing)
                    if hard:status="仅参考"
                    entry="页面有申请入口文字" if source.get("entry_visible") else "申请入口未核实"
                    validity=fields.get("validity") or "日期未知"
                    checks=hard+missing+[entry+"，"+validity+"，投递前核实在招状态与资格"]
                elif not source.get("entry_visible"):checks.insert(0,"申请入口未核实。"+(checks[0] if checks else ""))
            if status=="可优先投" and (not url or not (source.get("entry_visible") or job.get("entry_visible")) or
                    not (source.get("origin_verified") or job.get("origin_verified"))):
                status="需核对"
                checks=["投递前复核原站岗位详情及申请入口"]+checks
            item=dict(id=sid,title=clean(title),url=url,stage=stage,status=status,refs=claims,
                      city=job.get("city",""),cohort=job.get("cohort",""),
                      duty=clean(job.get("duty") or body)[:260],require=clean(job.get("require"))[:230],
                      entry_visible=bool(source.get("entry_visible") or job.get("entry_visible")),
                      check=clean(checks[0]) if checks else "")
            pool.setdefault(url or sid,item)
    return sorted(pool.values(),key=lambda j:(j["status"]=="仅参考",j["status"]!="可优先投",
                  j["status"]!="原页已核，资格待核",not j["entry_visible"],j["stage"]=="类型待确认"))[:10]


def shortlist(pool,blocks):
    # The writer ranks sourced roles. Never trust a generated employer, URL or eligibility.
    indexed={p["id"]:p for p in pool}
    chosen={}
    for block in blocks:
        code=block.get("job")
        if isinstance(code,str) and code in indexed:chosen.setdefault(code,block)
    ranked=sorted(pool,key=lambda p:(p["status"]=="仅参考",p["status"]!="可优先投",
                       p["status"]!="原页已核，资格待核",not p.get("entry_visible"),list(chosen).index(p["id"]) if p["id"] in chosen else len(pool)))
    result=[]
    for stage in ("实习","正职"):
        match=next((p for p in ranked if p["stage"]==stage and p["status"]!="仅参考"),None)
        if match:result.append(match)
    result.extend(p for p in ranked if p not in result and p["id"] in chosen)
    needed=min(2,len(ranked))
    for p in ranked:
        if len(result)>=needed:break
        if p not in result:result.append(p)
    return [(p,chosen.get(p["id"])) for p in sorted(result[:3],key=ranked.index)]


def practice(plan):
    """Return current, uncompleted work only. Reading and practice share the existing budget."""
    if not plan or not plan.get("routes"):return {}
    from .learning import selected,passed
    route=plan["routes"][plan["pick"]]
    cost=route["cost"]
    locked=passed(plan)
    tasks=[t for t in selected(plan) if t["id"] not in locked]
    if not tasks:return {}
    items=[]
    for t in tasks:
        mins=t["minutes"]
        if len(mins)!=4 or any(type(m)!=int or m<0 for m in mins):return {}
        items.append(dict(id=t["id"],name=t["name"],output=t["output"],gate=t["gate"],
                          fail=t["fail"],minutes=mins))
    if sum(sum(t["minutes"]) for t in items)!=cost["net_minutes"]:return {}
    return dict(project=route["name"],tasks=items,net=cost["net_minutes"],buffer=cost["buffer_minutes"],
                limit=plan["budget"]["available"],shortfall=cost["shortfall"])


def guides(plan,work):
    """URLs have to be carried from the resource registry, never extracted from prose."""
    if not plan:return []
    tasks=work.get("tasks",[])
    targets={t["id"]:t for t in tasks}
    sources={r.get("id"):r for r in plan.get("resource_sources",[]) if r.get("id")}
    groups={}
    seen=set()
    for r in plan.get("resources",[]):
        rid=r.get("id")
        src=sources.get(rid,{})
        url=link(src.get("url"))
        if not url or url!=r.get("url") or url in seen or not r.get("title"):continue
        if r.get("topic")=="数据工程" and r.get("platform")=="csdiy.wiki" and not re.search(
                "数据工程|数据管道|数据仓库|ETL|data engineering|data pipeline",r["title"]+" "+r.get("quote",""),re.I):
            continue
        task=targets.get(r.get("task_id"))
        if r.get("task_id") and not task:continue
        if not task and tasks:
            if not r.get("topic") and len(tasks)==1:task=tasks[0]
            from .learning_catalog import topics
            task=task or next((t for t in tasks if r.get("topic") in topics(" ".join(
                t[k] for k in ("name","gate","output")))),None)
            if not task and r.get("topic"):
                # Permit a clearly marked related reading when its evidence actually overlaps
                # a task, not merely a broad route label.
                skills=set(topics(r.get("title","")+" "+r.get("quote","")))
                matches=[t for t in tasks if skills.intersection(topics(t["name"]+" "+t["gate"]))]
                if len(matches)!=1:continue
                task=matches[0]
        name=task["id"] if task else ""
        project=r.get("platform")=="github.com" or r.get("kind") in ("专项练习","完整工程","作品参考")
        focus=clean(r.get("topic") or r.get("chapter"))
        step=clean(r.get("use"))
        if project and str(r.get("file_url","")).startswith(url.rstrip("/")+"/blob/"):
            url=link(r["file_url"]) or url
        step=re.sub(r"^(?:第\d+周\s*)?(?:[A-Za-z]+\d+(?:_\d+)?\s+)","",step)
        materials=groups.setdefault(name,[])
        if task and any(p["project"]==project for p in materials):continue
        materials.append(dict(id=rid,task=name,title=clean(r["title"]),url=url,focus=focus,
                            project=project,kind=r.get("kind") if project else "课程选读",
                            location=clean(r.get("match")),entry="、".join(r.get("entries",[])[:2]) or clean(r.get("chapter")),
                            step=step,details=clean(r.get("quote"))[:150]))
        seen.add(url)
    result=[]
    order={task["id"]:i for i,task in enumerate(tasks)}
    for key,materials in sorted(groups.items(),key=lambda row:order.get(row[0],len(tasks))):
        task=targets.get(key)
        for item in sorted(materials,key=lambda m:m["project"]):
            if task:
                item["taskName"]=task["name"]
                item["minutes"]=task["minutes"][int(item["project"])]
            result.append(item)
    return result


def directions(role):
    if role=="行业分析":return ""
    return """写给当事人直接使用的正式方案。用具体动作说明下一步，说明已有能力如何迁移到实际工作。
将影响决策的限制集中为一次具体核对或验证动作。避免重复“没有证据、尚未证明、不足以、不能证明”等审计措辞。保留硬性资格冲突、事实边界和真实不确定性。不得把团队成果写为个人独立完成。
如有岗位清单，在岗位选择页按相关性优选2至3个不同岗位。兼顾近期实习与毕业后正式工作，只选给定岗位。每岗一个小节，job 填岗位 id，refs 包含对应判断。标题由程序绑定原招聘页，正文逐岗写清工作内容、哪段个人经历能迁移、行业场景为何需要它、准备或投递行动。仅供参考的样本只说明准备价值，缺个人材料时用条件式建议。不得自行补写资格与招聘状态。
如有实践计划，解释项目服务谁、交付物、先做的关键操作和最容易出错的地方。任务表由程序插入实践项目页，不重复逐周列时间。资源页逐个提供 guides，每项 resource 填资源 id，intro 依据资料简介解释课程或仓库内容，method 用约80字写清选读重点、动手方法、在个人项目改造哪一步以及如何自测。不虚构课程章节名、视频、代码路径或地址。分项分钟是整项学习或实现的可用时间，涵盖个人项目动手时间，不能全部分给看课或阅读代码。长周期先选读课程再做仓库练习，回到自己的作品做独立测试。短周期只取最关键部分。有用时解释为何选择该资源。没有资源时直接给出现有项目的具体操作。
岗位、资源、任务表所在页面正文每页约180至300字。其余页面约300至450字。行业部分保留观点、企业应用、反例和改判条件。"""+(
    "独立交付要更深入，逐岗解释必需与优先、届别、到岗和简历准备，逐项实践给出入口、异常示例、通过标准与失败补救。仅展开本角色的相关内容。" if role!="group" else
    "按原目标区分当前实践与后续阶段，长期规划要交付各阶段的具体成果及转向条件。")
