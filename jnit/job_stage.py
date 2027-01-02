"""Distinguish the positions requested from the type stated on each listing."""
import re


def requested(text):
    # Experience in an internship is not a request for another internship.
    clean=re.sub(r"(?:有过|做过|已有|参加过)?实习(?:经历|经验|证明|期间|时做过)", "", text)
    intern=r"实习|internship"
    full=r"全职|正职|正式岗|社招|校招|应届|正式工作|正式职位"
    exclude=r"(?:不(?:想|要|考虑|看|找|含|包括|接受|需要)|排除|不要看|无需|不想找|不考虑做)\s*(?:找|看|做|考虑)?"
    only=r"(?:只|仅)(?:要|想|考虑|看|查|找|搜索|限定|投|接受|需要|投递)*\s*"
    def match(prefix,kind):
        return re.search(prefix+"(?:"+kind+")",clean,re.I)
    if match(exclude,intern) or match(only,full) or re.search("只.{0,5}(?:校招|全职|正职|应届)岗",clean):return ("正职",)
    if match(exclude,full) or match(only,intern):return ("实习",)
    if match("",intern) and not match("",full):return ("实习",)
    if match("",full) and not match("",intern):
        if re.search("应届|校招",clean) and re.search("大[一二三四五]|研[一二三]|在校|在读|读研",clean):
            return ("实习","正职")
        return ("正职",)
    if not match("",intern) and re.search("在职|跳槽|转岗|工作了?\\d+年",clean):return ("正职",)
    return ("实习","正职")


def label(title,body="",url=""):
    heading=title+" "+str(body)[:180]
    if (re.search(r"实习生|实习岗|日常实习|暑期实习|实习招聘|实习职位|实习要求|每周实习|实习时长|实习期[限为]|连续实习|\bintern(?:ship)?\b",heading,re.I)
            or re.search(r"实习(?:[（( -]|$)",title) or "/intern/" in url):
        return "实习"
    if re.search(r"社招|社会招聘|全职|正式岗|正职|应届|校招|校园招聘|毕业生招聘|\bfull[- ]time\b",heading,re.I):
        return "正职"
    return "类型待确认"


def query(entry,stage,context):
    def qualify(values):
        terms=[re.sub(r"实习生?|应届生?|校招|校园招聘|社招|正职|全职|正式岗","",s).strip() for s in values]
        word="实习生" if stage=="实习" else ("社招" if re.search("社招|在职|跳槽",context)
                 else "校招" if re.search("学生|大[一二三四五]|研[一二三]|本科|毕业|校园|读研|在读|校招|应届|硕士",context) else "全职")
        return [s for s in terms if s]+[word]
    return dict(entry,terms=qualify(entry["terms"]),retry=qualify(entry["retry"]) if entry.get("retry") else [],
                stage=stage)


def expand(entries,context,limit):
    """Keep the existing request budget and permitted hosts for both streams."""
    stages=requested(context)
    result=[]
    seen=set()
    for e in entries:
        for stage in stages:
            item=query(e,stage,context)
            key=tuple(item["terms"]),tuple(item["hosts"]),item["product"]
            if key not in seen:
                seen.add(key)
                result.append(item)
    return result[:limit]


def listing(url):
    from urllib.parse import urlsplit,parse_qs
    parsed=urlsplit(url)
    query={key.lower() for key in parse_qs(parsed.query)}
    if query.intersection({"jobid","positionid","jobunionid","job_id","position_id"}):return False
    return bool(query.intersection({"keywords","keyword","query","searchkey"}) or
                re.search(r"/(?:search|positions?|joblist|jobs|list)/?$",parsed.path,re.I))


def verify_group_jobs(model,artifact):
    """Check the exact quoted passages, without assuming the applicant meets the requirements."""
    from .market_sources import verify_public
    from .job_audit import deadline
    from datetime import date
    if not getattr(model,"delivery_enabled",False) or hasattr(model,"frozen_pages"):return
    cache=model.__dict__.setdefault("_listing_checks",{})
    pairs=[]
    for source in artifact.get("sources",[]):
        url=source.get("url","")
        if not url or listing(url):continue
        quotes=[f["quote"] for f in artifact.get("findings",[]) if f.get("quote")
                and f.get("state")=="supported" and source.get("id") in f.get("evidence_refs",[])]
        if not quotes:continue
        source["validity"]=deadline(source.get("text",""),date.today().isoformat())[0]
        pairs.append((source,tuple(sorted(set(quotes)))))
    if not pairs:return
    missing=[dict(s,verify_quotes=q,accessed=date.today().isoformat()) for s,q in pairs if (s["url"],q) not in cache]
    trace={}
    if missing:
        verify_public(missing,trace)
        for s,r in zip(missing,trace["origin_checks"]):
            cache[(s["url"],next(q for original,q in pairs if original["id"]==s["id"]))]=r
            if r.get("seconds") or r.get("http_status"):
                model.calls.append(dict(tool="job_original",query=s["url"],**r))
    records=[]
    for s,q in pairs:
        receipt=dict(cache[s["url"],q],id=s["id"])
        records.append(receipt)
        s["verification"]=receipt["status"]
        s["origin_verified"]=receipt["verified"]
        s["entry_visible"]=receipt.get("entry_visible",False)
        from .job_audit import graduation,qualification,attendance
        body=s.get("text","")
        s["requirements"]=receipt.get("conditions") or dict(cohort=graduation(body),degree=qualification(body)[0],attendance=attendance(body)[1])
        s["verified_quotes"]=[v for v,matched in zip(q,receipt.get("quote_matches",[])) if matched]
        if receipt.get("closed"):s["closure"]=receipt["closed"]
    artifact.setdefault("search_trace",{}).update(origin_checks=records,origin_verified=sum(v["verified"] for v in records))
