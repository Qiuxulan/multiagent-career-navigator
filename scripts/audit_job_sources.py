"""Audit configured recruitment search coverage without running a discussion."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from time import perf_counter
from jnit.model import Model
from jnit.site_search import allowed
from jnit.market_sources import quality_jd


def main():
    rules = json.loads(Path("jnit/search_sites.json").read_text(encoding="utf-8"))
    groups = ["科技招聘", "国企招聘", "跨行业招聘", "综合招聘", "校园招聘"]
    jobs = [("来源检查", group, host, "招聘 岗位职责 任职要求")
            for group in groups for host in rules["groups"][group]]
    for topic, terms in [("具身智能", "具身智能 机器人 算法 招聘 任职要求"),
                         ("制造业自动化", "自动化工程师 PLC 制造 招聘 岗位职责")]:
        jobs += [(topic, group, host, terms) for group in ("综合招聘", "国企招聘", "校园招聘")
                 for host in rules["groups"][group]]
    folder = Path("runs") / ("job-source-audit-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    folder.mkdir(parents=True, exist_ok=True)
    def one(job):
        topic, group, host, terms = job
        model = Model()
        query = terms + " site:" + host
        started = perf_counter()
        rows = model.search_sites(query)
        candidates = []
        for row in rows:
            url = str(row.get("url") or "")
            title = str(row.get("title") or "")
            body = str(row.get("content") or "")
            inside = allowed(url, [host])
            reason = "非目标域名" if not inside else quality_jd(title, body, url, "")
            relevant = topic == "来源检查" or bool(re.search(
                "具身|机器人|VLA|灵巧手|运动控制" if topic == "具身智能" else "PLC|自动化|电气|工控", title+body, re.I))
            if not relevant and not reason: reason = "主题不符"
            candidates.append(dict(title=title, url=url, date=row.get("date") or row.get("published_at") or "",
                in_domain=inside, eligible=not reason, exclusion=reason, text=body))
        call = model.calls[-1] if model.calls else {}
        return dict(topic=topic, group=group, host=host, query=query,
            seconds=round(perf_counter()-started, 2), http_status=call.get("http_status"),
            error=call.get("error"), returned=len(rows),
            in_domain=sum(c["in_domain"] for c in candidates),
            eligible=sum(c["eligible"] for c in candidates), candidates=candidates)
    records = []
    print(str(folder), flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        for result in pool.map(one, jobs):
            records.append(result)
            (folder/"result.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps({k:v for k,v in result.items() if k != "candidates"}, ensure_ascii=False), flush=True)
    print("completed", len(records), flush=True)

if __name__ == "__main__":
    main()
