"""Bounded local evidence shared by independent tasks. No execution of attached files."""
import ast
import csv
import io
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import PurePosixPath

from .deliverables import clean
from .personal.index import tokens
from .personal.privacy import public_candidate, PROFILE_LINE, metric_spacing


def order_totals(text):
    table=csv.DictReader(io.StringIO(text.lstrip('\ufeff')))
    header=table.fieldnames or []
    if not {'order_id','state','amount','updated_at'}<=set(header):return
    if len(set(header))!=len(header):raise ValueError("重复表头")
    latest={}
    count=0
    for row in table:
        key=row['order_id'].strip()
        if not key or not row['state'].strip():raise ValueError("订单编号或状态缺失")
        stamp=datetime.fromisoformat(row['updated_at'].strip())
        count+=1
        if key in latest:
            if stamp==latest[key][0] and row!=latest[key][1]:raise ValueError("同一时间存在冲突状态")
            if stamp<=latest[key][0]:continue
        latest[key]=(stamp,row)
    totals={}
    for _,row in latest.values():
        if row["state"].strip().lower()!="paid":continue
        amount=Decimal(row["amount"])
        if not amount.is_finite() or abs(amount)>10**15:raise ValueError("金额无效")
        name=clean(row.get('store') or '全部')[:25]
        n,value=totals.get(name,(0,Decimal(0)))
        totals[name]=(n+1,value+amount)
    if not count:return
    value=sum((v for _,v in totals.values()),Decimal(0))
    fmt=lambda v:format(v.normalize(),'f')
    paid=sum(n for n,_ in totals.values())
    parts='，'.join(f"{name} 店 {n} 笔、{fmt(v)} 元" for name,(n,v) in sorted(totals.items())[:8]) if 'store' in header else ''
    return dict(type="orders",title="订单去重与实收",columns=header,
        method="按 order_id 保留 updated_at 最新的一行，再对 state=paid 的记录计数并以十进制汇总 amount。",
        result=f"原始 {count} 条，去重后 {len(latest)} 个订单，有效 {paid} 笔，实收 {fmt(value)} 元。"+parts,
        values=dict(rows=count,orders=len(latest),paid=paid,amount=fmt(value)))


def order_probes():
    """Run fixed synthetic examples only. Never run SQL from a local attachment."""
    import sqlite3
    db=sqlite3.connect(":memory:")
    try:
        db.execute("CREATE TABLE orders(order_id TEXT, amount INTEGER, state TEXT, updated_at TEXT)")
        db.executemany("INSERT INTO orders VALUES(?,?,?,?)",[
            ("X",10,"paid","09:00"),("X",10,"cancelled","10:00"),("Y",20,"paid","09:00"),("Z",None,"paid","09:00")])
        query="""WITH seq AS (
          SELECT *, row_number() OVER (PARTITION BY order_id ORDER BY updated_at DESC) AS rn FROM orders
        ) SELECT count(*),count(amount),sum(amount) FROM seq WHERE rn=1 AND state='paid'"""
        raw=db.execute(query).fetchone()
        filtered=db.execute(query+" AND amount IS NOT NULL").fetchone()
        return dict(type="synthetic",id="S1",refs=[],title="取消与空值测试（合成）",
            method="单独建测试表，不混入原始订单。X 在 09:00 付款 10、10:00 取消。Y 付款 20。Z 已付款，金额为 NULL。按时间倒序取每单最新记录，再筛选 paid。",
            result=f"X 不计入。保留空值时 COUNT(*)={raw[0]}、COUNT(amount)={raw[1]}、SUM(amount)={raw[2]}。过滤空金额后 COUNT(*)={filtered[0]}、SUM(amount)={filtered[2]}。若同一订单同一时刻状态冲突，应报错或补充排序键。仅复算示例，未运行提交的脚本。",
            values=dict(raw=list(raw),filtered=list(filtered)))
    finally:
        db.close()


def group_probe():
    """A portable baseline when the portfolio describes a DB but contains no data."""
    import sqlite3
    sql="WITH demo(category,amount) AS (VALUES ('A',100),('A',NULL),('B',50)) SELECT category,COUNT(*),COUNT(amount),SUM(amount) FROM demo GROUP BY category ORDER BY category"
    db=sqlite3.connect(":memory:")
    try:
        values=[list(row) for row in db.execute(sql)]
    finally:
        db.close()
    return dict(type="group_probe",id="S2",refs=[],title="分组查询验收样例（合成）",
        method=sql,result="只用合成表 demo(category,amount)，三行 (A,100)、(A,NULL)、(B,50)。按组依序核对 COUNT(*)、COUNT(amount)、SUM(amount)。"+
        "；".join(f"{k} 组为 {n}、{valid}、{amount}" for k,n,valid,amount in values)+"。仅核对本地样例，真实工程仍需另验。",values=values)


def retrieval_metrics(text):
    if not re.search(r"\b(?:cases|samples|test_cases)\s*=",text):return
    tree=ast.parse(text)
    cases=None
    for stmt in ast.walk(tree):
        if isinstance(stmt,ast.Assign) and any(isinstance(t,ast.Name) and t.id in ("cases","samples","test_cases") for t in stmt.targets):
            if cases is not None:return
            cases=ast.literal_eval(stmt.value)
    if not isinstance(cases,(tuple,list)) or not cases:return
    if not all(isinstance(r,(list,tuple)) and len(r)==2 and type(r[0]) in (int,str) and isinstance(r[1],(list,tuple)) for r in cases):return
    scores={str(k):sum(target in ranked[:k] for target,ranked in cases) for k in (1,2)}
    n=len(cases)
    return dict(type="retrieval",title="检索命中率",method="仅解析静态样例。每个目标在前 K 位出现计 1 次，命中数除以查询数。未执行上传脚本。",
        result="，".join(f"Hit@{k} = {hits}/{n}（{100*hits/n:.2f}%）" for k,hits in scores.items())+"。仅代表这批样例。",
        values=dict(total=n,hits=scores))


def locator(row):
    parts=row['path'].split('/')[1:]
    # No absolute path, user name, or machine-specific root in a deliverable.
    name='/'.join(parts if len(parts)<3 else [parts[0],'…',parts[-1]])
    name=clean(name)[:130]
    page=f"第 {row['page']} 页，" if row.get('page') else ''
    return name+' · '+page+f"第 {row['start']}–{row['end']} 行"


def collect(session, task, *, existing=(), trace=None, overview=False):
    """Read only catalogued public passages. Reserve a slot per relevant project."""
    if session.overview is None:session.prepare()
    index=session.index
    trace=dict(trace or {})
    found={}
    def add(r,score):
        if not r or r.get("kind")!="local_file" or r.get("reference_only") or not public_candidate(r):return
        if not overview and PROFILE_LINE.search(metric_spacing(r.get('text',''))):return
        if (not overview and r.get('category')=='profile') or re.search(r"(?i)(?:[A-Z]:\\Users\\|api[_-]?key\s*[:=]\s*['\"]?[^\s]{12}|password\s*[:=])",r['text']):return
        key=(r["path"],r.get("page"),r["start"])
        if key not in found or found[key][0]<score:found[key]=(score,r)
    if index:
        for row in existing:add(row,12)
        if not existing:
            trace["opened"]=index.expand([task],overview=True)
        small=len(index.files)<=18
        if overview:
            pass
        elif small:
            for r,idx in index.entries:
                if idx:
                    for line in idx.candidate_passages(list(idx.catalog)[:18],max_per_file=3):
                        add(index.annotate(line,r),20)
        else:
            public=[f for f in index.files if public_candidate(f) and not f.get("reference_only")]
            # Identify project folders from the inventory, never hard-code a user's project names.
            queries=[task,"项目 报告 功能 实现 测试 评估 指标 结果 系统"]
            if re.search("SQL|数据|管道|分析|工程",task,re.I):
                queries+=["数据清洗 指标 数据库 SQL 查询 事务 回滚 数据接入 设计 实验"]
            if re.search("智能体|检索|RAG|Agent",task,re.I):
                queries+=["检索 评测 召回 重排 对照 实验 工具调用"]
            names=sorted({f["relative_path"].split('/')[0] for f in public if "/" in f["relative_path"]})
            named=[n for n in names if any(x.lower() in task.lower() for x in re.findall(r'[a-zA-Z]{4,}',n))]
            for n in names:
                label=re.sub(r"^[0-9]+[_-]?(?:项目|课程)[_-]?","",n)
                if n not in named and len(label)>=2 and label in task:named.append(n)
            for group in (named+[n for n in names if '项目' in n and n not in named])[:5]:
                matches=[f for f in public if f['relative_path'].startswith(group+'/')]
                choices=sorted(matches,key=lambda f: (not re.search("报告|README|设计|总结|说明|评估|测试",f['relative_path'],re.I),len(f['relative_path'])))[:8]
                if group in named:
                    examples=[f for f in matches if re.search(r"(?i)/(?:test_|datasets?\.|init_data|manual-acceptance|.*验证报告|.*接入.*说明)",f["relative_path"])]
                    choices=list({f['relative_path']:f for f in choices+examples[:6]}.values())
                index.open_related(choices[:2])
                for r,idx in index.entries:
                    paths=[x["relative_path"] for x in choices if r["id"]==x["material_id"]]
                    if paths and idx:
                        for j,row in enumerate(idx.search(' '.join(queries),limit=9 if group in named else 4,paths=paths,expand=False)):
                            add(index.annotate(row,r),25-j+(6 if group in named else 0))
            for q in queries:
                for j,row in enumerate(index.search(q,limit=12)):add(row,14-j/2)
            if named and not re.search("其他项目|全部项目|所有项目|其他课程|全部材料",task):
                scoped={k:v for k,v in found.items() if any("/"+n+"/" in v[1]["path"] for n in named)}
                if scoped:found=scoped
    words=set(tokens(task))
    def key(pair):
        score,row=pair
        path=row['path']
        return score+min(12,len(words.intersection(tokens(row['text'])))) + 4*bool(re.search("负责|本人|独立完成|分工",row['text']))-6*bool(re.search("任务书|大纲|参考文献|要求说明",path))
    ranked=[r for _,r in sorted(found.values(),key=key,reverse=True)]
    selected=[];seen=set()
    for pass_no in range(2):
        for r in ranked:
            if len(selected)>=(24 if overview else 12):break
            from .personal.overview import unit
            group=unit(dict(r,relative_path=r['path'].split('/',1)[-1]))
            if (not pass_no and group in seen) or any(x['path']==r['path'] for x in selected):continue
            selected.append(r);seen.add(group)
    rows=[];computations=[];notes=[]
    for r in selected:
        rid="M"+str(len(rows)+1)
        # A cropped passage is never used as the full input for a statistic.
        path=PurePosixPath(r['path'])
        entry=next((idx for res,idx in index.entries if res['id']==r['material_id']),None) if index else None
        rel='/'.join(path.parts[1:])
        item=entry.catalog.get(rel,{}) if entry else {}
        body=r['text']
        if item and item['size']<64000 and path.suffix.lower() in ('.csv','.py') and r.get('start')==1:
            try:
                passages=list(entry.candidate_passages([rel],max_per_file=2))
                if len(passages)==1 and not passages[0]["truncated"] and passages[0]['text']==body:
                    calc=(order_totals if path.suffix.lower()=='.csv' else retrieval_metrics)(body)
                    if calc:computations.append(dict(calc,id="K"+str(len(computations)+1),refs=[rid]))
            except (SyntaxError,ValueError,TypeError,InvalidOperation,KeyError,AttributeError,RecursionError,csv.Error):
                notes.append(f"{rid} 的数据格式或口径存在歧义，未出具自动复算数值。")
        excerpt=clean(body[:620])
        if not excerpt:continue
        label=locator(r)
        rows.append(dict(id=rid,location=label,quote=excerpt,kind="材料摘录",
                         fingerprint=str(r.get("revision",""))[:12]))
    stats=session.overview.get("stats",{})
    trace.update(index_stats=stats,local_hits=len(rows),phase=trace.get("phase","focused"))
    summary={k:int(stats.get(k) or 0) for k in ("discovered","indexed","chunks","reused","error_count","deferred")}
    summary["selected"]=len(rows)
    return dict(rows=rows,calculations=computations,stats=summary,notes=notes),trace


def packet(evidence,limit=400):
    return [dict(id=r["id"],file=r["location"],excerpt=r["quote"][:limit]) for r in evidence["rows"]]+[
        dict(id=x["id"],result=x["result"],method=x["method"],inputs=x["refs"]) for x in evidence["calculations"]]
