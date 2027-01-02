"""Bounded public search, local inputs and verifiable originals for single-role reports."""
import hashlib
import re
from datetime import date
from urllib.parse import urlsplit
from .site_search import _requests, allowed, canonical, domains, source_url, RULES, snippet, _terms
from .model import mask_contacts
from . import job_stage

J_HOSTS=["jobs.bytedance.com","shixiseng.com","nowcoder.com"]
I_HOSTS=["youzan.com","ccfa.org.cn","stats.gov.cn","zhaopin.com"]
DEFAULTS={name for v in RULES["groups"].values() for name in v}|set(I_HOSTS)
DATE=r"(20\d{2})[\-年./](\d{1,2})[\-月./](\d{1,2})日?"


def stamp(text):
    for m in re.finditer(DATE,text):
        try:return date(*map(int,m.groups())).isoformat()
        except ValueError:continue
    return ""


def split_input(task,prefix):
    """Accept numbered rows in chat or a pasted Markdown table. Never mix with live pages."""
    parts=re.split(r"\n本轮变更[：:]",task)
    latest=parts[-1]
    first=parts[0]
    rx=re.compile(r"(?mi)^\s*(?:[-*|]\s*)?("+prefix+r"\d+)(\s*副本)?(?:\s*[\|：:、.]\s*|\s+)")
    matches=list(rx.finditer(first))
    docs=[]
    if matches:
        for i,m in enumerate(matches):
            body=first[m.end():(matches[i+1].start() if i+1<len(matches) else len(first))].strip(" |\r\n")
            docs.append((m[1].upper()+("副本" if m[2] else ""),body))
        sentence=first[:matches[0].start()]
    else:
        split=re.split(r"(?:岗位原文|JD原文|职位原文|材料原文|调研原文|产品说明原文|岗位描述原文|JD)[：:]\s*",first,maxsplit=1,flags=re.I)
        sentence=split[0]
        if len(split)>1 and len(split[1])>30:
            docs=[(prefix+str(i+1),body) for i,body in enumerate(re.split(r"\n\s*[-=]{3,}\s*\n",split[1]))]
        elif prefix=="J" and re.search(r"职位描述|岗位职责|工作职责",first) and re.search(r"任职要求|岗位要求|职位要求|任职资格",first) and "\n" in first:
            docs=[("J1",first)]
            sentence=first.splitlines()[0]
    if len(parts)>1:sentence+="\n"+"\n".join(parts[1:])
    if len(parts)>1 and rx.search(latest):
        return split_input(sentence.splitlines()[0]+"\n"+latest,prefix)
    return sentence,docs[:12],latest if len(parts)>1 else ""


def source(rid,body,title="",url="",published="",**meta):
    body=mask_contacts(body.strip())
    host=(urlsplit(url).hostname or "").removeprefix("www.")
    return dict(id=rid,title=title[:155] or body.splitlines()[0][:65] or rid,url=url,host=host,
                text=body,kind="检索正文" if url else "用户材料",date=stamp(published) or stamp(body[:115]) if url else "",
                accessed=date.today().isoformat() if url else "",fingerprint=hashlib.sha256(body.encode()).hexdigest()[:16],**meta)


def safe_words(value):
    if not isinstance(value,list):return []
    result=[]
    for word in value[:5]:
        if not isinstance(word,str) or re.search("简历|本人|我|每周|毕业|手机号|在读|投递",word):continue
        result.extend(_terms([word])[:3])
    return list(dict.fromkeys(result))[:5]


def targets(brief,task):
    values=[t for t in ("数据分析","数据开发") if t in task]
    for raw in brief.get("targets",[])[:2]:
        if not isinstance(raw,str):continue
        public=safe_words([raw])
        if not public:continue
        label=re.sub(r"(?:的|相关|应届生?|校招|校园招聘|招聘|岗位|职位|实习生?|全职|正职)+$",""," ".join(public))[:22]
        if label and not any(label in v or v in label for v in values):values.append(label)
    return list(dict.fromkeys(values))[:2]


def site_scope(model,role,task):
    selected=domains(getattr(model,"site_settings",{}).get(role,[]))
    if selected:return selected
    if re.search(r"只(?:在|查|搜索|看|用)|限定|仅(?:从|在|查|搜索)|指定网站",task):
        return domains(list(dict.fromkeys(re.findall(r"(?i)(?<![\w@.])(?:[a-z0-9-]+\.)+[a-z]{2,9}\b",task)))[:12])
    return []


def build_queries(prefix,brief,task,scope,goals):
    result=[]
    def add(group,terms,hosts,retry,minimum=1,goal="",kind="一般检索"):
        if not terms or not hosts:return
        result.append(dict(product="J02" if prefix=="J" else "I03",group=group,terms=terms,suffix="",
                           hosts=hosts,retry=retry,minimum=minimum,goal=goal,kind=kind))
    if prefix=="J":
        stages=job_stage.requested(task)
        for n in range(2 if len(stages)>1 and len(goals)>1 else 3):
            for g in goals:
                for stage in stages:
                    default=J_HOSTS if stage=="实习" else ["jobs.bytedance.com","job.chinatelecom.com.cn","liepin.com"]
                    hosts=scope[n::3] if scope else [default[n]]
                    if n==1 and len(stages)>1 and len(goals)>1:hosts=scope[1::3]+scope[2::3] if scope else default[1:]
                    if not hosts:continue
                    alias={"数据开发":"数据仓库开发","数据分析":"商业分析"}.get(g,g)
                    add(g,[g]+(["岗位职责"] if n==2 else []),hosts,[alias,"任职要求"],2,g)
                    result[-1]=job_stage.query(result[-1],stage,task)
    else:
        retail=bool(re.search("零售|门店|超市|商超",task))
        changed=bool(re.search("百强|不同范围|不同地区|大型连锁",task))
        if retail and re.search("自动|报表|网上零售",task):
            last_year=str(date.today().year-1)
            surveys=["中国连锁Top100","同样本","销售规模",last_year] if changed else ["零售企业","数字化","创新案例",last_year]
            specs=[
                ("产品功能",["门店","经营日报","自动","退款"],["经营分析","报表"],"youzan.com"),
                ("行业调查",surveys,["中国连锁Top100","口径调整","门店数"],"ccfa.org.cn"),
                ("统计原表",["全国网上零售额","实物商品",last_year+"年"],["实物商品网上零售额","全年"],"stats.gov.cn"),
                ("人才需求",["零售","数据分析师","招聘需求","人才报告"],["零售业","招聘","同比","报告"],"zhaopin.com")]
            if changed:specs=[specs[1],specs[2],specs[0],specs[3]]
        else:
            specs=[]
            for i,v in enumerate(brief.get("search",[])[:4]):
                if not isinstance(v,dict):continue
                kind=v.get("kind","行业调查")
                if kind not in ("产品功能","行业调查","统计原表","人才需求","企业披露","反例"):kind="行业调查"
                host=v.get("host","")
                if not isinstance(host,str) or host not in DEFAULTS:host=""
                specs.append((kind,safe_words(v.get("terms")),safe_words(v.get("retry")),host))
        for i,(group,terms,retry,host) in enumerate(specs):
            fallback={"产品功能":"产品公示","行业调查":"统计原表","统计原表":"统计原表","人才需求":"人才报告","企业披露":"企业披露","反例":"统计原表"}[group]
            add(group,terms,scope or ([host] if host else RULES["groups"][fallback]),retry,kind=group)
    return result


def clean_url(url):
    url=source_url(url)
    parts=urlsplit(url)
    if parts.hostname and parts.hostname.endswith(("shixiseng.com","nowcoder.com","jobs.bytedance.com")):
        if re.search("/jobs/detail/|/intern/|/position/",parts.path):
            return parts._replace(query="",fragment="",path=parts.path.replace("/campus/m/","/campus/")).geturl()
    if parts.hostname in ("ccfa.org.cn","www.ccfa.org.cn"):
        url=parts._replace(scheme="https").geturl()
        url=re.sub(r"(?i)%ef%bc%89$","",url)
    return url


def quality_jd(title,body,url,goal):
    host=urlsplit(url).hostname or ""
    name=title+" "+body[:95]
    if re.search("岗位列表|职位列表|招聘岗位汇总|职位搜索|面试经验|求职攻略|实习招聘网|面经|实习生招聘信息",title) or "/jobs/hr/" in url:
        return "聚合或经验页"
    if 'nowcoder.com' in host and '/jobs/detail/' not in url:return "非岗位详情"
    if 'shixiseng.com' in host and '/intern/' not in url:return "非岗位详情"
    if not (re.search("职位描述|岗位职责|负责|岗位描述|工作内容|职责|Responsibilities",body,re.I)
            and re.search("任职|资格|要求|熟悉|掌握|具备|Qualifications|Requirements",body,re.I)):
        return "职责或要求不完整"
    aliases={"数据分析":"数据分析|数据科学|商业分析|经营分析|分析师|商业智能|data analyst",
             "数据开发":"数据开发|数仓|数据仓库|数据工程|数据平台|大数据研发|数据研发|大数据开发"}
    if re.search("AI应用|大模型应用|智能体",goal,re.I):
        aliases[goal]=r"AI.?应用|大模型|智能体|Agent|LLM|RAG|生成式AI"
    if goal and not re.search(aliases.get(goal,re.escape(goal)),name,re.I):return "方向不符"
    return ""


def outdated(title,link,body,published,task):
    stamp_text=title+" "+link+" "+published+" "+body[:160]
    years=[int(y) for y in re.findall(r"(?<!\d)(20[0123]\d)(?:年|[-./]|\d{2}/)",stamp_text)]
    requested=[int(y) for y in re.findall(r"(20[0123]\d)年",task)]
    minimum=min(requested) if requested else date.today().year-2
    return bool(years and max(years)<minimum)


def acquire(model,prefix,brief,task,scope,goals,prior=None):
    links=re.findall(r'https?://[^\s，。；、<>）\]"]+',task)
    exact=set()
    plan=[]
    for link in links[:8]:
        if not allowed(link,scope or list(DEFAULTS)):continue
        p=urlsplit(link)
        exact.add(canonical(clean_url(link)))
        terms=re.findall(r'[\w-]{4,}',p.path)[-2:]
        if terms:
            plan.append(dict(product=prefix+"02",group="指定链接",terms=terms,suffix="",hosts=[p.hostname],retry=[],goal="",kind="指定链接"))
    if not links:plan=build_queries(prefix,brief,task,scope,goals)
    log=[];seen=set();batches=[];reject=[]
    for item,repeat,query,rows,event in _requests(model,plan,log,10 if prefix=="J" else 7):
        if not rows and event.get("error") in ("ReadTimeout","ConnectTimeout","ConnectionError","Timeout","HTTP 502","HTTP 503"):
            rows=model.search_sites(query)
            event=next((c for c in reversed(model.calls) if c.get("query")==query),{})
            repeat=True
        batch=[]
        record=dict(group=item["group"],product=item['product'],hosts=item["hosts"],query=query,retry=repeat,
                    returned=len(rows),eligible=0,dropped={},error=event.get('error',''))
        log.append(record)
        for rank,r in enumerate(rows):
            if not isinstance(r,dict):continue
            link=r.get("url")
            if not allowed(link,item["hosts"]) or any(r.get(k) and not allowed(r[k],item["hosts"]) for k in ("canonical_url","final_url","redirect_url")):
                reason="非指定域名"
            else:
                link=clean_url(link)
                title=str(r.get('title') or '')
                body=r.get("content")
                reason=""
                if links and canonical(link) not in exact:reason="非指定链接"
                elif not isinstance(body,str) or len(body.strip())<110:reason="缺少正文"
                elif canonical(link) in seen:reason="重复链接"
                elif prefix=="J":
                    reason=quality_jd(title,body,link,item["goal"])
                    stage=job_stage.label(title,body,link)
                    if not reason and item.get("stage")=="实习" and stage!="实习":reason="非实习方向"
                    if not reason and item.get("stage")=="正职" and stage=="实习":reason="非正职方向"
                elif "stats.gov.cn" in link and ("/zs/tjwh/" in link or ".pdf" in link) and "网上零售额" in "".join(item["terms"]):reason="优先统计发布原页"
                elif re.search(r"youzan\.com/search|/search[/?]|/list[/.?]",link):reason="聚合页"
                elif (item["group"] in ("行业调查","统计原表","人才需求") and outdated(title,link,body,str(r.get("date") or r.get("published_at") or ""),task)):reason="超出时间范围"
                elif re.search(r"/(?:jobdetail|jobs|companydetail)/",link) or re.search("招聘信息|招聘职位",title):reason="单个招聘页"
                elif item["kind"]=="人才需求" and not re.search("样本|调研|招聘需求同比|职位数|岗位数|统计周期|调查",body):reason="缺少招聘统计"
            if reason:
                record["dropped"][reason]=record["dropped"].get(reason,0)+1
                continue
            seen.add(canonical(link))
            terms=item["terms"]+(['退款','手动','自动','门店'] if item["kind"]=='产品功能' else [])
            raw=body.strip()
            excerpt=snippet(raw,terms,2300 if prefix=="I" else 1850)
            if prefix=="J" and len(raw)>1850:
                excerpt=raw[:1550]+"\n…\n"+raw[-300:]
            if prefix=="I" and "stats.gov.cn" in link:
                m=re.search(r"20\d\d年[，,]\s*全国网上零售额.{1,18}亿元",raw)
                if m:excerpt=raw[max(0,m.start()-760):m.start()+1040]
            chosen=source("",excerpt,title,link,str(r.get("date") or r.get("published_at") or ""),
                         category=item["kind"],goal=item["goal"],query_index=len(log),rank=rank)
            if prefix=="J":chosen["stage"]=stage
            score=sum(3 if t in title else 1 if t in excerpt else 0 for t in terms)-rank/6
            if prefix=="J":
                score+=2*bool(re.search("截止|投递时间",excerpt))+2*bool(re.search("天[/／]周|每周",excerpt))
                score-=4*bool(re.search("已下线|已结束|停止招聘|已过期",excerpt))
            else:
                if "招聘" in title and item["kind"]!="人才需求":
                    score-=5
                if item["kind"]=="行业调查":
                    score+=5*bool(re.search("样本|调查|百强|Top100|创新案例",title,re.I))
                    score+=8*bool(re.search("统计口径调整|同样本|案例脱颖而出",excerpt))
                if item["kind"]=="产品功能" and "/doc/" in link:score+=6
                if item["kind"]=="统计原表":score+=4*bool(re.search("全国网上零售额.{1,12}亿元",excerpt))
            batch.append((score,chosen))
        record["eligible"]=len(batch)
        batches.append([x for _,x in sorted(batch,key=lambda z:-z[0])])
    pages=[]
    while any(batches):
        for batch in batches:
            if batch:pages.append(batch.pop(0))
    trace=dict(queries=log,selected=0,chars=0,candidates=len(pages),excluded=reject,
               public_terms=[p["terms"] for p in plan[:2]],
               stop="完成指定检索" if pages else "未获得符合范围的详情正文",
               source_mode="指定链接" if links else "联网检索")
    if links and len(exact)<len(links):trace["excluded"].append("部分链接不在允许范围，未访问。")
    return pages,trace


def public_job_text(raw):
    """Only public JobPosting markup on the same document. Don't mix multiple listings."""
    import html,json
    listings=[]
    for block in re.findall(r"""(?is)<script\b[^>]*type=["']application/ld\+json["'][^>]*>(.*?)</script>""",raw):
        try:
            doc=json.loads(block)
        except (ValueError,RecursionError):continue
        records=doc if isinstance(doc,list) else [doc]
        if isinstance(doc,dict) and isinstance(doc.get("@graph"),list):records+=doc["@graph"]
        for row in records:
            if isinstance(row,dict) and (row.get("@type")=="JobPosting" or
                    isinstance(row.get("@type"),list) and "JobPosting" in row["@type"]):
                listings.append(row)
    plain=lambda s:html.unescape(re.sub(r"<[^>]+>"," ",s))
    text=plain(re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1>"," ",raw))
    if len(listings)==1:
        text+="\n"+"\n".join(plain(listings[0][k]) for k in
            ("title","description","qualifications","responsibilities","skills","educationRequirements")
            if isinstance(listings[0].get(k),str))
        for k in ("qualifications","responsibilities","skills","educationRequirements","experienceRequirements"):
            values=listings[0].get(k)
            if isinstance(values,list):
                text+="\n"+"\n".join(plain(v) for v in values if isinstance(v,str))
    return text


def original_link(url, location):
    """One public HTTPS canonicalization on the original host only."""
    from urllib.parse import urljoin
    if not isinstance(location,str) or not location or "\\" in location:return
    dest=urljoin(url,location)
    parts=urlsplit(dest)
    if (parts.scheme=="https" and parts.netloc.lower()==urlsplit(url).hostname
            and dest!=url and not job_stage.listing(dest)):
        return dest


def verify_public(pages,trace):
    """Check the exact extract on an allowlisted original. HTTP 200 alone proves nothing."""
    import html,time,requests
    from concurrent.futures import ThreadPoolExecutor
    from .cancellation import check_stop
    def one(p):
        event=dict(id=p["id"],verified=False,status="仅检索正文",seconds=0)
        url=p["url"]
        origin=urlsplit(url)
        if (origin.scheme not in ("http","https") or origin.username is not None or origin.password is not None
                or ":" in origin.netloc or origin.hostname not in {
            "jobs.bytedance.com","www.shixiseng.com","www.nowcoder.com","www.youzan.com",
            "talent.alibaba.com","vta.maker.haier.net","careers.tencent.com","join.qq.com",
            "jobs.bilibili.com","www.liepin.com","m.liepin.com","wwq.ncss.cn","hdu.ncss.cn",
            "job.chinatelecom.com.cn",
            "www.stats.gov.cn","www.ccfa.org.cn","ccfa.org.cn","www.zhaopin.com","zhaopin.meituan.com"}):return event
        start=time.perf_counter()
        try:
            from contextlib import ExitStack
            with ExitStack() as stack:
                def fetch(link):
                    return stack.enter_context(requests.get(link,timeout=(6,12),allow_redirects=False,stream=True))
                res=fetch(url)
                if res.status_code in (301,302,303,307,308):
                    dest=original_link(url,getattr(res,"headers",{}).get("Location"))
                    if dest:
                        check_stop()
                        event["redirect_status"]=res.status_code
                        event["canonical_path"]=urlsplit(dest).path
                        res=fetch(dest)
                event['http_status']=res.status_code
                if res.status_code!=200:
                    event["status"]="原站未核到正文，HTTP "+str(res.status_code)
                    return event
                data=bytearray()
                for chunk in res.iter_content(16384):
                    data.extend(chunk)
                    if len(data)>1200000 or time.perf_counter()-start>16:break
                charset=res.encoding if res.encoding and res.encoding.lower() not in ("iso-8859-1","ascii") else "utf8"
                text=data.decode(charset,errors="replace")
                text=public_job_text(text)
                event["entry_visible"]=bool(re.search(r"立即投递|申请职位|投递简历|立即申请|申请该职位|Apply now",text,re.I))
                compact=lambda s:re.sub(r"\s+","",s)
                proof=p.get("verify_quotes",[])
                if not job_stage.listing(url) and (proof or any(k in origin.path for k in ("/position/", "/jobs/detail/", "/intern/","/jobdetail/"))):
                    closed=re.search(r"该职位已下线|该岗位已下线|职位已关闭|该职位已结束招聘|该职位已停止招聘",text)
                    if closed:
                        event.update(status="原站明确关闭",closed=closed[0])
                        return event
                event["quote_matches"]=[len(compact(q))>=6 and compact(q) in compact(text) for q in proof]
                event["verified"]=bool(proof) and all(event["quote_matches"])
                if event["verified"]:
                    # Only keep source-backed constraints. An excerpt is not the whole listing.
                    from .job_audit import graduation,attendance,qualification,deadline
                    fragments=p.get("text","").split("…")
                    spans=[s for s in fragments if len(compact(s))>=6 and compact(s) in compact(text)]
                    body="。".join(spans or proof)
                    event["conditions"]=dict(cohort=graduation(body),degree=qualification(body)[0],
                                             attendance=attendance(body)[1],
                                             validity=deadline(body,date.today().isoformat())[0])
                event["status"]=("原站逐字核对成功" if event["verified"] else
                                 "仅部分引文与原页一致" if any(event["quote_matches"]) else "仅检索正文，原站未匹配完整引文")
        except (requests.RequestException,LookupError,ValueError) as exc:
            event["error"]=type(exc).__name__
            event["status"]="原站读取失败，仅检索正文"
        finally:
            event["seconds"]=round(time.perf_counter()-start,3)
        return event
    check_stop()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(one,pages))
    for p,res in zip(pages,results):
        p.pop("verify_quotes",None)
        p["verification"]=res["status"]
        if res.get("closed"):
            p["closure"]=dict(quote=res["closed"],checked=p["accessed"],method="原站正文")
    trace["origin_checks"]=results
    trace["origin_verified"]=sum(r["verified"] for r in results)
    check_stop()
