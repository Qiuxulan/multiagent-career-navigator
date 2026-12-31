"""Find a bounded, attributable passage in an official manual for a concrete operation."""
import html
import re
import time
from datetime import datetime,timezone
from urllib.parse import urlsplit
import requests
from .site_search import allowed, domains, RULES

# Only fixed public pages. No local filename, snippet, or user query is transmitted.
MANUALS=[
    (r"row_number|去重|窗口函数|最新状态","https://www.sqlite.org/windowfunctions.html",
     "SQLite 窗口函数","row_number()",r"row_number\(\)\s+(?:The number of the row|Rows are numbered)[^.]{1,165}\.",
     "按业务主键分区，按时间倒序编号，逐条核对每组第一条。","把同一编号的记录按时间排列，对照第一条的状态。"),
    (r"参数绑定|绑定参数|参数化|占位符|sqlite3","https://docs.python.org/3/library/sqlite3.html",
     "Python sqlite3","How to use placeholders to bind values in SQL queries",r"(?:Always use|Instead, use|Instead, you should use) (?:DB-API.{0,28})?placeholders?[^.]{1,150}\.",
     "固定查询模板，仅替换参数，记录返回行数与异常输入。","保留原始 SQL 和参数清单，用两组输入手工比对结果。"),
    (r"汇总|聚合|金额|总量|group by|求和|实收|sum\(","https://www.sqlite.org/lang_aggfunc.html",
     "SQLite 聚合函数","sum() 与 total()",r"(?:The )?sum\(\) and total\(\) aggregate functions return[^.]{1,120}\.",
     "对同一组分别计算计数和求和，再加入一条空值记录，核对差异。","对照原始明细手算非空值的合计。"),
    (r"CSV|逗号分隔","https://docs.python.org/3/library/csv.html",
     "Python CSV","DictReader",r"Create an object that operates like a regular reader[^.]{1,220}\.",
     "读出首行字段，缺少必需列时给出错误行和列。","先在文本编辑器里比对表头和样例行。"),
]


def manual_lookup(model,plan):
    custom=domains(getattr(model,'site_settings',{}).get("学习规划",[]))
    hosts=custom or domains(RULES["groups"]["开发文档"])
    chosen=plan['routes'][plan['pick']]
    subject=chosen['project']+' '+' '.join(t['name']+' '+t['gate'] for t in plan["shared"]+chosen["tasks"])
    rows,sources=[],[]
    trace=dict(queries=[],products=['L05'],verified_sources=0,selected=0,chars=0)
    for keyword,url,title,chapter,pattern,use,alternative in MANUALS:
        if len(rows)>=2 or len(trace["queries"])>=3:break
        if not allowed(url,hosts) or not re.search(keyword,subject,re.I):continue
        record=dict(query=chapter,group="开发文档",product="L05",url=url,returned=0,eligible=0)
        trace["queries"].append(record)
        start=time.monotonic()
        try:
            with requests.get(url,timeout=(3,5),allow_redirects=False,stream=True) as res:
                record["http_status"]=res.status_code
                if res.status_code!=200:continue
                body=bytearray()
                for data in res.iter_content(16384):
                    body.extend(data)
                    if len(body)>1200000:break
                txt=re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1>"," ",body.decode("utf8","replace"))
                text=" ".join(html.unescape(re.sub(r"<[^>]+>"," ",txt)).split())
                record["returned"]=1
                match=re.search(pattern,text,re.I)
                if not match:continue
                quote=match[0]
                rid=f"WEB{len(rows)+1}"
                date=datetime.now(timezone.utc).date().isoformat()
                source=dict(id=rid,url=url,title=title,text=quote,date=date)
                sources.append(source)
                record["eligible"]=1
                rows.append(dict(**source,quote=quote,chapter=chapter,use=use,alternative=alternative,
                    kind="开发文档",fee="未核实",hours=None,time_quote="",platform=urlsplit(url).hostname,
                    language="外文",prereq="本地运行示例前，确认安装对应工具。"))
        except requests.RequestException as exc:
            record['error']=type(exc).__name__
        finally:
            record["seconds"]=round(time.monotonic()-start,3)
    trace.update(selected=len(rows),verified_sources=len(rows),chars=sum(len(r['text']) for r in rows))
    return rows,sources,trace
