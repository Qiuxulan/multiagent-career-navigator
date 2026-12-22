"""Versioned learning references. Source text never implies verified mastery."""
import json
import re
import sqlite3
from urllib.parse import quote
from pathlib import Path

ROOT=Path(__file__).resolve().parent/'data'/'learning'
DB=ROOT/'catalog.sqlite'
ACTIVE_REPOS=('nilbuild/developer-roadmap','huggingface/agents-course')
ALIASES={'缓存':'redis cache','消息队列':'message queue kafka','智能体':'agent','大模型':'llm language model','推理':'inference serving','后端':'backend','数据库':'database sql','微调':'fine tuning','并发':'concurrency','操作系统':'operating systems','分布式':'distributed','深度学习':'deep learning'}

def build():
    con=sqlite3.connect(DB)
    con.execute('CREATE TABLE IF NOT EXISTS resources (path TEXT PRIMARY KEY, repo TEXT, url TEXT, revision TEXT, text TEXT, retrieved TEXT)')
    con.execute('DELETE FROM resources')
    con.execute('CREATE TABLE IF NOT EXISTS metadata (path TEXT PRIMARY KEY, value TEXT)')
    con.execute('DELETE FROM metadata')
    manifest_path=ROOT/'manifest.json'
    manifest=json.loads(manifest_path.read_text(encoding='utf8')) if manifest_path.exists() else []
    count=0
    for entry in manifest:
        if entry.get('error') or entry['repo'] not in ACTIVE_REPOS:continue
        folder=ROOT/entry.get('folder',entry['repo'].replace('/','__'))
        for f in (folder/p for p in entry.get('files',[])):
            if not f.is_file() or f.suffix.lower() not in ('.md','.mdx','.json','.yaml','.yml'):continue
            if 'license' in f.name.lower():continue
            rel=f.relative_to(folder).as_posix()
            body=f.read_text(encoding='utf8')
            if f.suffix=='.json':
                try:
                    graph=json.loads(body)
                    if isinstance(graph,dict) and 'nodes' in graph:
                        body='Roadmap graph, edges are layout connections, not verified prerequisites.\n'+body
                except ValueError:pass
            url=f"https://github.com/{entry['repo']}/blob/{entry['revision']}/{quote(rel)}"
            path=str(f.relative_to(ROOT))
            con.execute('INSERT OR REPLACE INTO resources VALUES (?,?,?,?,?,?)',(path,entry['repo'],url,entry['revision'],body,entry['retrieved']))
            heading=re.search(r'^#\s+(.+)',body,re.M)
            reported=[line.strip() for line in body.splitlines() if re.search(r'课时|学时|学习时长|学习时间|hours?\b|workload|duration',line,re.I)][:8]
            meta=dict(title=heading.group(1) if heading else Path(rel).stem.split('@')[0],
                      duration_evidence=reported,hours_source='SOURCE_REPORTED' if reported else 'UNSPECIFIED',
                      estimated_hours=None,source_path=rel)
            con.execute('INSERT INTO metadata VALUES (?,?)',(path,json.dumps(meta,ensure_ascii=False)))
            count+=1
    con.commit()
    con.close()
    return count

def search(query,limit=3):
    if not DB.exists():return []
    for key,value in ALIASES.items():
        if key in query:query+=' '+value
    terms=set(re.findall(r'[a-zA-Z][a-zA-Z0-9+-]{2,}|[\u4e00-\u9fff]{2,}',query.lower()))
    terms-= {'official','documentation','教程','官方教程','实践','示例','学习','入门','先修知识','学习成本'}
    if not terms:return []
    hits=[]
    with sqlite3.connect(DB) as con:
        for path,repo,url,revision,body,date,metadata in con.execute('SELECT r.*,m.value FROM resources r LEFT JOIN metadata m ON r.path=m.path'):
            if repo not in ACTIVE_REPOS:continue
            if Path(path).suffix.lower() in ('.json','.yaml','.yml'):continue
            meta=json.loads(metadata or '{}')
            meta['prerequisite_evidence']=[
                line.strip()[:240] for line in body.splitlines()
                if re.search(r'prerequisite|先修|前置要求',line,re.I)
            ][:4]
            meta['duration_evidence']=[line[:240] for line in meta.get('duration_evidence',[])][:4]
            low=body.lower()
            title=meta.get('title',Path(path).stem)
            score=sum(min(low.count(t),5)+8*(t in title.lower()) for t in terms if t in low or t in title.lower())
            if not score:continue
            pos=min((low.find(t) for t in terms if t in low),default=0)
            start=max(0,pos-180)
            text=body[start:start+3000]
            hits.append((score,{**meta,'kind':'正文','title':repo.split('/')[-1]+' / '+title,'url':url,
                 'text':text,'time':date,'date':None,'revision':revision,'origin':'downloaded_reference',
                 'note':meta.get('note','时长候选行只供核对原文。路线图连线仅作结构参考。')}))
    hits.sort(key=lambda x:-x[0])
    unique={}
    for _, source in hits:
        unique.setdefault(source['title'],source)
    return list(unique.values())[:limit]
