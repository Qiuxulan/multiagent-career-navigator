"""Refine a saved search audit and check one source page per configured host."""
import json, re, sys, html
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from urllib.parse import urlsplit
import requests

DETAIL = re.compile(r"jobdesc\.html|posDetail\.html|/positions/|position-detail|/position/|/jobdetail/|/jobs/detail/|/intern/|/job/detail|/job/|/a/\d+|/student/jobs/.+/detail|showgw|show_job_detail|getOnePosition|jobdetail\.html|/jobs/CC|/job_detail|/recruitment/", re.I)
def main():
    folder=Path(sys.argv[1]); rows=json.loads((folder/"result.json").read_text(encoding="utf-8"))
    def qualify(p,topic):
        if not p["in_domain"]:return "非目标域名"
        if not DETAIL.search(p["url"]):return "未识别为单岗详情"
        if not p["eligible"]:return p["exclusion"]
        body=p["title"]+" "+p["text"]
        if topic=="具身智能" and not re.search("具身|VLA|人形|灵巧|模仿学习",body,re.I):return "仅相邻机器人岗位"
        if topic=="制造业自动化" and not ("PLC" in body.upper() or re.search("自动化|电气|自控",p["title"])):return "仅相邻岗位"
        return ""
    for r in rows:
        for p in r["candidates"]:p["audit_exclusion"]=qualify(p,r["topic"])
        r["detail_candidates"]=sum(not p["audit_exclusion"] for p in r["candidates"])
        candidates=[p for p in r["candidates"] if not p["audit_exclusion"]]
        r["recent_30_days"]=sum(bool(p["date"]) and 0<=(date.today()-date.fromisoformat(p["date"][:10])).days<=30 for p in candidates)
    selected=[]
    for r in rows[:16]:
        ps=[p for p in r["candidates"] if not p["audit_exclusion"]]
        if ps:selected.append((r["host"],max(ps,key=lambda p:p["date"])))
    def fetch(pair):
        host,p=pair; result=dict(host=host,title=p["title"],url=p["url"],date=p["date"])
        try:
            with requests.get(p["url"],timeout=(5,12),headers={"User-Agent":"Mozilla/5.0"},stream=True) as res:
                result["http_status"]=res.status_code
                data=bytearray()
                for chunk in res.iter_content(16384):
                    data.extend(chunk)
                    if len(data)>=500000:break
                raw=data.decode(res.encoding if res.encoding and res.encoding.lower()!="iso-8859-1" else "utf-8",errors="replace")
                raw=re.sub(r"<script\b[^>]*>.*?</script>|<style\b[^>]*>.*?</style>"," ",raw,flags=re.S|re.I)
                text=html.unescape(re.sub("<[^>]+>"," ",raw))
                result["body_chars"]=len(text.strip())
                result["job_sections_on_page"]=bool(re.search("任职|资格|职位要求|岗位要求|Qualifications|Requirements",text,re.I) and re.search("职责|工作内容|Responsibilities",text,re.I))
                result["status_excerpt"]=[m.group() for m in re.finditer(r"[^。\n]{0,25}(?:截止|已结束|已下线|停止招聘|投递|申请职位)[^。\n]{0,60}",text)][:4]
                result["excerpt"]=re.sub(r"\s+"," ",text)[:700]
        except requests.RequestException as exc:result["error"]=type(exc).__name__
        return result
    with ThreadPoolExecutor(max_workers=4) as pool:checks=list(pool.map(fetch,selected))
    (folder/"page-checks.json").write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding="utf-8")
    (folder/"refined.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf-8")
    for r in rows:print(r["topic"],r["host"],r["returned"],r["detail_candidates"],r["recent_30_days"])
    for c in checks:print(json.dumps({k:v for k,v in c.items() if k not in ("excerpt","status_excerpt")},ensure_ascii=False))
if __name__=="__main__":main()
