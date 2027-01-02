"""Single-role career and industry products. No delegation or private material access."""
import re
from collections import Counter
from datetime import date
from . import industry_audit as ia, job_audit as ja
from .market_sources import split_input,source,stamp,targets,site_scope,acquire,DEFAULTS
from .independent import attach
from .deliverables import clean
from .agents import Reply

PLAN="""你负责将用户问题拆为可搜索的任务，不回答问题。输出 JSON
{"targets":["职业方向（去掉城市和实习后缀）"],"sector":"雇主行业","scene":"场景和岗位活动","hypothesis":"待核对的具体判断","search":[{"kind":"产品功能/行业调查/统计原表/人才需求","host":"官方域名","terms":["对象","操作"],"retry":["同义词"]}]}。
最多两个目标，不要因已识别一个职业而省去用户提到的另一方向。行业任务覆盖每个方向的争议，分别搜索原始产品功能、实际业务案例、行业调查与人才趋势报告，单个招聘页不能替代这些资料。只用公开非个人关键词，禁止姓名、路径、帐号、链接。"""

def ask(model,stage,prompt,data):
    small={**data}
    if "原文" in data:small["原文"]=[dict(v,text=v["text"][:1200]) for v in data["原文"]]
    return model.ask_bounded("market."+stage,prompt,data,small)


def finish(doc,pages,trace):
    trace.update(selected=len(pages),chars=sum(len(p["text"]) for p in pages),verified_sources=len(pages))
    doc["trace"]=trace
    doc["sources"]=pages
    doc["checked"]=date.today().isoformat()
    doc["evidence"]=dict(rows=[],calculations=[],notes=[],stats=dict(selected=len(pages)))
    by={p["id"]:p for p in pages}
    findings=[]
    for x in doc.get('jobs',[])+doc.get('registry',[]):
        p=by[x["id"]]
        q=x.get("duty") or x["quote"]
        statement=(x["company"]+" · "+x["name"]+"　"+x['status']) if "company" in x else x["meaning"]
        findings.append(dict(product="J02" if doc["code"]=="J01" else "I03",statement=statement,quote=q,
                             state="supported" if p["url"] else "assumed",evidence_refs=[p["id"]]))
    if pages and pages[0]["url"] and "origin_checks" not in trace:
        from .market_sources import verify_public
        for x in doc.get("jobs",[])+doc.get("registry",[]):
            by[x["id"]]["verify_quotes"]=[x["duty"],x["require"]] if "duty" in x else [x["quote"]]
        verify_public(pages,trace)
    art=dict(status="done",findings=findings,products=[doc["code"]],changes=doc.get("changes",[]),
             unresolved=[l for l,v in doc["checks"] if not v],search_trace=trace,sources=[p for p in pages if p['url']])
    return attach(Reply(answer=doc["lead"]+"\n"+doc["next"],artifact=art),doc)


def packets(pages):
    return [dict(id=p["id"],title=p["title"],host=p["host"],text=p["text"]) for p in pages]


def by_id(raw):
    return {x['id']:x for x in raw.get("items",[]) if isinstance(x,dict) and isinstance(x.get('id'),str)}


def desired_count(task):
    m=re.search(r"(?:每(?:个)?方向|各|每类|找|需要|至少|共)\s*(?:找|查|看|要|给我)?\s*(\d+|[一二三四五六七八九十两])\s*(份|条|家|个)",task)
    return max(1,int(ja.number(m[1]))) if m else 3


def closure_receipts(path=None):
    """Accept only date-bound, negative checks. A manual receipt can never certify an opening."""
    import json
    from pathlib import Path
    path=path or Path(__file__).resolve().parents[1]/"runs"/"market_closures.json"
    try:
        data=json.loads(path.read_text(encoding="utf8"))
    except (OSError,ValueError):
        return {}
    if not isinstance(data,list):return {}
    return {x["url"]:dict(quote=x["quote"],checked=x["checked"],method="动态页面人工抽查")
            for x in data if isinstance(x,dict) and x.get("checked")==date.today().isoformat()
            and x.get("quote") in ("该职位已下线","该岗位已下线","职位已关闭","已停止招聘") and isinstance(x.get("url"),str)}


def career(model,task,pages,trace,goals,online,prior,delta):
    old=prior.get("jobs",[])
    when=stamp(task) if not online and re.search("核对|截至|基准日",task) else ""
    when=when or date.today().isoformat()
    person=ja.candidate(task)
    quota=desired_count(task)
    if online and trace["source_mode"]=="联网检索":
        pool=ja.shortlist(pages,goals,min(quota,5),prior.get("sources",[]))
    else:pool=pages[:10]
    jobs=[];kept=[];seen=set();sent=set()
    for attempt in range(2):
        if not pool:break
        pool=pool[:10]
        for i,p in enumerate(pool):
            if not p["id"]:p['id']="J"+str(len(sent)+i+1)
        raw=ask(model,"jobs",ja.JOB_PROMPT,{"原文":packets(pool)})
        mapping=by_id(raw)
        sent.update(p["url"] or p["id"] for p in pool)
        for p in pool:
            job=ja.extract(p,mapping.get(p["id"],{}))
            if not job:
                trace["excluded"].append(p["id"]+" 缺可定位的雇主、职责或条件")
                continue
            key=(job['company'],job["code"] or job["name"],job['city'],job["batch"])
            if key in seen:
                trace["excluded"].append(p["id"]+" 同雇主、岗位、城市和批次，合并")
                continue
            seen.add(key)
            jobs.append(ja.decide(job,person,p["text"],when))
            kept.append(p)
        if not online or attempt or trace["source_mode"]=="指定链接":break
        counter=Counter(j['direction'] for j in jobs)
        pool=[]
        for goal in goals:
            more=min(5,quota)-counter[goal]
            if more>0:
                pool.extend([p for p in pages if p['goal']==goal and p["url"] not in sent][:more])
    if online and kept:
        from .market_sources import verify_public
        for job,p in zip(jobs,kept):
            p["verify_quotes"]=[job["duty"],job["require"]]
        verify_public(kept,trace)
        receipts=closure_receipts()
        for job,p,record in zip(jobs,kept,trace["origin_checks"]):
            if not record["verified"] and p["url"] in receipts and not p.get("closure"):
                p["closure"]=receipts[p["url"]]
                p["verification"]="动态页面人工复核，岗位已下线"
            job.update(closure=p.get("closure"),origin_pending=not record["verified"],entry_visible=record.get("entry_visible",False))
            ja.decide(job,person,p["text"],when)
    ja.prioritize(jobs)
    matrix=ja.matrix(jobs)
    counts=Counter(j['direction'] for j in jobs)
    gaps=[]
    if online and trace["source_mode"]=="联网检索":
        gaps=[f"{g} 目标 {quota} 份，核实 {counts[g]} 份，缺 {quota-counts[g]} 份" for g in goals if counts[g]<quota]
        if gaps:trace["stop"]="定向补查后样本仍不足，保留差额"
    changes=[]
    if old:
        old_by={x["url"] or x["id"]:x for x in old}
        same=0
        prior_sources={p['id']:p for p in prior["sources"]}
        for prev in old:
            original=prior_sources[prev['id']]
            new=ja.decide(dict(prev),person,original["text"],prior['asof'])
            if old and (new["conflicts"]!=prev["conflicts"] or new["checks"]!=prev["checks"]):
                changes.append(f"{prev['company']} · {prev['name']}（上版 {prev['id']}）　"+("、".join(prev["conflicts"]) or prev["status"])+" → "+
                               ("、".join(new["conflicts"]) or "原资格冲突已解除")+"。"+("，".join(new["checks"]) or new["status"]))
        same=sum((x["url"] or x["id"]) in old_by for x in jobs)
        changes.insert(0,f"按上版 {len(old)} 份原文单独重算用户条件。当前有 {same} 份同链接或同编号，新增 {len(jobs)-same} 份。")
    elig=sum(j["status"]=="可优先投" for j in jobs)
    if jobs:
        first=jobs[0]
        lead=("建议优先了解" if first["status"]=="可优先投" else "建议先对照")+first["company"]+"的"+first["name"]+"。"
        if first["status"]=="仅参考":lead+="这份样本用于提炼作品目标，优先寻找符合当前条件的同类岗位。"
        elif first["checks"]:lead+="准备投递时，先"+first["checks"][0]+"。"
        if elig:lead+=f"共核对 {len(jobs)} 个岗位，{elig} 个可优先投。"
    else:lead="建议补充目标雇主的招聘详情页，核对具体职责与投递条件。"
    advice=[]
    for m in matrix[:12]:
        name=m["name"]
        need=[j["id"] for j in jobs if j["skills"].get(name,{}).get("type")=="必需"]
        if not need and name not in person["known"] and name not in task:continue
        known=name in person["known"]
        action={"SQL":"提交一次去重、分组与异常值对照，保留查询和预期输出。",
                "Python":"用脚本清洗订单或日志，附输入样本、断言与失败记录。",
                "Spark":"展示一次分区或数据倾斜前后的执行计划。","Excel":"用一份明细复核透视表与公式口径。"}.get(name,"按相关岗位第一项职责做可复现示例，附输入、操作和结果。")
        advice.append(dict(name=name,refs=need or m["refs"],basis="用户自述掌握，待作品核实" if known else "尚缺可验证材料",action=action))
    evidence=next((a for a in advice if "尚缺" in a['basis']),None)
    next_step=(evidence["name"]+"　"+evidence["action"] if evidence else "补充一份具体 JD 或确认毕业时间、到岗周期和项目记录。")
    person.pop("availability",None)
    doc=dict(code="J01",title="岗位核验与投递优先级",lead=lead,next=next_step,asof=when,profile=person,
        statement=clean(task)[:550],jobs=jobs,matrix=matrix,advice=advice,changes=changes,gaps=gaps,
        counts=dict(counts),quota=quota,dated=sum(j["validity"]=="在标示期内" for j in jobs),
        checks=[("有效岗位正文",bool(jobs)),("方向与目标数量",not gaps and bool(jobs)),
                ("逐岗原文与来源",bool(jobs) and all(j["duty"] and j["require"] for j in jobs)),
                ("技能统计分母一致",bool(matrix) and all(sum(m["counts"].values())==len(jobs) for m in matrix)),
                ("资格判断及下一步",bool(jobs) and bool(next_step))])
    return finish(doc,kept,trace)


def industry(model,task,pages,trace,online,delta,brief):
    pool=ia.shortlist(pages) if online else pages
    for i,p in enumerate(pool):
        if not p["id"]:p["id"]="I"+str(i+1)
    survey=ia.sample_rates(pool,delta) if not online else None
    inputs=packets(pool)
    if survey and delta and not survey["comparable"]:
        for row in inputs:
            if row["id"]==survey["refs"][0]:
                row["text"]="用户修订取代旧表。"+delta
    raw=ask(model,"sector",ia.I_PROMPT,{"目标":task[:1200],"程序复算":survey,"原文":inputs}) if pool else {}
    verified=ia.verify(pool,by_id(raw),trace)
    ids={x['id'] for x in verified}
    kept=[p for p in pool if p['id'] in ids]
    assessments=ia.conclusions(raw,verified,survey)
    independent=len({x["publisher"] for x in verified if not x["original"]})
    changes=[]
    if survey:
        a,b=survey["rates"]
        lead=f'两期门店采用率分别是 {a}% 和 {b}%。'
        if survey["comparable"]:
            lead+=f'同一批样本变化 {survey["points"]} 个百分点。'
            if survey["relative"] is not None:lead+=f'相对变化 {survey["relative"]}%。'
        else:
            lead+="两期口径不同，分别陈列，撤回同一批门店增长的判断。"
            changes.append("当前用户修订优先于初始原表，原表仅供追溯。")
        lead+="门店使用率无法说明分析岗位减少的幅度。"
    elif verified:
        lead=next((c["reason"] for c in assessments if c["grade"] in ("缺少依据","不可直接比较")),verified[0]["meaning"])
    else:lead="没有获得能逐字核对的公开原文，当前判断暂不成立。"
    for row in verified:
        if survey and row["id"] in survey["refs"]:
            row["meaning"]="历史调查原表，当前数值见复算。" if delta else "门店样本内部采用情况。"
            if delta:row["scope"]="原表第二期已由 U1 修订，历史引文只作版本核查。"
    checks=[("存在原始引文",bool(verified)),("行业场景映射",bool(raw.get("mapping"))),
            ("判断逐条关联来源",bool(assessments)),("岗位边界与行动建议",bool(raw.get("action") and raw.get("impact")))]
    if survey:checks.append(("口径与复算可回查",survey["refs"][0] in ids))
    if online and re.search("自动|报表",task) and re.search("零售|门店|超市",task) and not trace["source_mode"]=="指定链接":
        checks.append(("产品功能有具体原句",any(re.search("生成.{0,10}报|报表|日报|周报",v["quote"]) and not v["original"] for v in verified)))
    if online and delta:
        changes.append("本轮重新按修订后的对象检索。不同地域、样本和指标仅分别列示，不换算为同一总体的变化。")
    if online and re.search("网上零售|百强",task):
        checks.append(("两组行业原始资料",all(any(p["host"].endswith(h) for p in kept) for h in ("ccfa.org.cn","stats.gov.cn"))))
    doc=dict(code="I01",title="行业证据与职业影响核验",lead=clean(lead),next=clean(raw.get("action")) or "提供带口径的原始报告或调整网站范围。",
            statement=clean(task)[:1100],revision=clean(delta)[:600],mapping=clean(raw.get("mapping")),hypothesis=clean(brief.get("hypothesis")),
            impact=clean(raw.get("impact")),change=clean(raw.get("change")),registry=verified,survey=survey,
            changes=changes,checks=checks,assessments=assessments,independent=independent)
    return finish(doc,kept,trace)


def standalone(model,role,task,history):
    prefix="J" if role=="职业匹配" else "I"
    text,docs,delta=split_input(task,prefix)
    prior=history.get("_previous_market") or {}
    scope=site_scope(model,role,text)
    online=not docs and not re.search("不联网|不要联网|无需联网|仅用原文|不需要联网",text)
    brief={}
    if online:
        if (prefix=="J" and (not targets({},text) or (len(targets({},text))<2 and re.search("与|和|、|或者|对比|比较",text)))) or (prefix=="I" and not re.search("零售|门店|商超|超市",text)):
            brief=ask(model,"plan",PLAN,dict(目标=text[:1400],允许的公开来源=sorted(scope or DEFAULTS)))
        if prefix=="I" and brief and not scope and not re.search("https?://",text):
            specs=brief.get("search") or []
            kinds={s.get("kind") for s in specs if isinstance(s,dict)}
            if len(kinds)<2 or not kinds.intersection({"产品功能","行业调查","企业披露","统计原表"}):
                revised=ask(model,"plan",PLAN+"当前只有单一性质材料，优先搜索不同来源的产品说明、真实使用案例、行业调研与相反证据。避免检索单个招聘职位。",
                    dict(目标=text[:1400],已有来源类别=sorted(str(k) for k in kinds),允许的公开来源=sorted(DEFAULTS)))
                if revised.get("search"):brief=revised
        goals=targets(brief,text) if prefix=="J" else []
        pages,trace=acquire(model,prefix,brief,text,scope,goals,prior)
    else:
        goals=[];pages=[]
        trace=dict(queries=[],source_mode="给定原文",excluded=[],stop="仅核对给定原文，不联网",candidates=len(docs))
        seen=set()
        for rid,body in docs:
            if rid.endswith("副本") or rid in seen:
                trace["excluded"].append(rid+" 输入标明重复或编号相同，已合并")
                continue
            if not body.strip():continue
            seen.add(rid)
            pages.append(source(rid,body,goal="",category="给定原文"))
    reply=career(model,text,pages,trace,goals,online,prior,delta) if prefix=="J" else industry(model,text,pages,trace,online,delta,brief)
    if online and role == "行业分析":
        from .zhihu import supplement,attach
        community=supplement(model,role,text,[dict(terms=t) for t in trace.get("public_terms",[])],
                             prefix+"Community")
        attach(reply.artifact,community)
        if community:
            reply.artifact["independent"]["community"]=community
        from .zhihu import outlook
        review=outlook(model,text,reply.artifact)
        if review:
            doc=reply.artifact["independent"]
            doc.update(outlook=review,lead=reply.artifact["brief"],change=review["signal"])
            reply.answer=doc["lead"]+"\n改变建议的信号　"+review["signal"]+"\n"+doc["next"]
    return reply
