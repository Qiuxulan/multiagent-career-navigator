"""Public learning sources. No personal text or model-generated URL leaves the process."""
import html
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
from urllib.parse import unquote, urljoin, urlsplit

import requests

from .cancellation import check_stop
from .site_search import allowed

INDEX = "https://csdiy.wiki/search/search_index.json"
SEARCH = "https://api.github.com/search/repositories"
MIN_STARS = 100

# Each outbound search uses one public topic, never the raw goal or file contents.
# Related skills may share a repository query, but keep their own task and gate.
SPECIALTIES = {
    "RAG": (r"(?<![A-Za-z0-9])RAG(?![A-Za-z0-9])|检索增强|向量检索|检索重排|retrieval.augmented", "rag examples"),
    "数据库系统": (r"\b(?:mysql|postgresql|innodb)\b|MySQL|PostgreSQL|数据库系统|关系数据库|数据库内核|索引优化|database systems?|database internals","database systems labs"),
    "存储引擎": (r"存储引擎|键值存储|键值数据库|单机读写|预写日志|写前日志|崩溃恢复|重启恢复|storage engine|key.value store|write.ahead log|log.structured|LSM.tree|\bWAL\b","key-value store"),
    "数据库事务": (r"锁冲突|事务隔离|并发控制|数据库事务|事务边界|SQLite.{0,20}(?:事务|并发)|transaction[s]?|concurrency control","database transactions examples"),
    "自动化测试": (r"pytest|单元测试|测试自动化|自动化测试|接口测试|接口自动化|unit testing|test automation","pytest examples"),
    "检索评测": (r"拒答判定|拒答评测|重排评测|检索评测|召回率|检索评估|召回评估|向量召回|information retrieval|retrieval evaluation|recall@|rag.{0,15}eval|evaluat\w*.{0,20}(?:RAG|retrieval)","rag evaluation examples"),
    "数据质量": (r"数据质量|数据契约|数据校验|数据一致性|data quality|data validation|dataframe validation|data contracts?|data testing","data quality examples"),
    "数据管道": (r"数据管道|工作流编排|任务调度|增量加载|airflow|data pipeline|\bETL\b","data pipeline examples"),
}
TOPICS = {
    **SPECIALTIES,
    "SQL": (r"(?<![a-z])SQL(?![a-z])|窗口函数|固定查询|语义查询|指标口径|多表关联|分组统计|聚合函数|group by|sqlite", "sql exercises"),
    "pandas": (r"pandas|数据清洗|dataframe|CSV|缺失值", "pandas exercises"),
    "Python": (r"python|pytest|调试|异常处理|错误处理|单元测试|异常拒绝|类型校验|字段校验|参数校验|Schema校验|Schema 校验|JSON解析|JSON 解析|异常输入回归|异常输入测试", "python exercises"),
    "可视化": (r"可视化|matplotlib|seaborn|visualization", "data visualization examples"),
    "统计学": (r"统计学|概率论|假设检验|statistics", "statistics exercises"),
    "机器学习": (r"机器学习|scikit.learn|machine learning|特征工程", "machine learning projects"),
    "深度学习": (r"深度学习|pytorch|deep learning", "pytorch examples"),
    "LLM": (r"大语言模型|大模型|LLM|智能体", "llm examples"),
    "数据分析": (r"数据分析|数据科学|data analysis|data science", "data analysis projects"),
    "数据工程": (r"数据工程|数据管道|数据契约|ETL|airflow|spark", "data engineering projects"),
    "数据结构": (r"数据结构|算法|data structures|algorithms", "algorithms exercises"),
    "操作系统": (r"操作系统|operating systems", "operating systems labs"),
    "计算机网络": (r"计算机网络|网络协议|computer network", "computer networking labs"),
    "前端": (r"前端|web开发|javascript|typescript|react|vue", "frontend projects"),
    "测试": (r"软件测试|自动化测试|test automation", "test automation examples"),
}
for name in ("FastAPI", "Django", "Flask", "Java", "Spring", "Docker", "Kubernetes",
             "Linux", "Redis", "Git", "Rust", "Golang", "C++", "C#", "Android", "Swift"):
    TOPICS[name] = (r"(?<![a-z])" + re.escape(name) + r"(?![a-z])", name + " examples")


PRACTICE = {
    "SQL": (r"求和|聚合|指标|计数|去重|JOIN|分组|COUNT\s*\(|SUM\s*\(|非空计数",
            "用同一份含空值的明细对照 COUNT(*)、COUNT(列) 和分组求和，写出差异原因"),
    "Python": (r"异常|报错|错误|解析|调试",
               "让一个输入触发异常，按调用栈定位并补一条防止复发的测试"),
    "pandas": (r"清洗|过滤|数据集|汇总",
               "对比清洗前后的行数、空值数和分组结果，列出一条被过滤的记录"),
}


def topics(text):
    return [key for key, (pattern, _) in TOPICS.items() if re.search(pattern, text, re.I)]


def targets(plan, queries, goal):
    """Select up to two gaps, preserving the model's skill order within each level."""
    candidates = []
    tasks = []
    weeks = {}
    diagnostics = []
    if plan:
        route = plan["routes"][plan["pick"]]
        for w in route["cost"]["schedule"]:
            for part in w["parts"]:
                weeks.setdefault(part["id"], w["week"])
        tasks = [t for t in plan["shared"] + route["tasks"] if t["id"] in weeks]
        for s in sorted(plan["skills"], key=lambda s: s["state"] != "补练"):
            if s["state"] != "可跳过":
                candidates.extend(topics(s["name"]))
                diagnostics.extend(topics(s.get("diagnose", "")))
        candidates.extend(diagnostics)
        candidates.extend(k for t in tasks for k in topics(t["name"]+" "+t["gate"]))
    if not candidates:
        candidates.extend(topics(goal))
    if "数据分析" in candidates and len(set(candidates)) > 1:
        candidates = [k for k in candidates if k != "数据分析"] + ["数据分析"]
    for q in queries if isinstance(queries, list) else []:
        if isinstance(q, dict) and isinstance(q.get("terms"), list):
            candidates.extend(topics(" ".join(str(t) for t in q["terms"])))
    if tasks:
        candidates.extend(k for t in tasks for k in topics(t.get("output","")))
    result = []
    for key in dict.fromkeys(candidates):
        # Prefer the actual implementation or verification step, not an unrelated task.
        def relevance(t):
            name, gate = t["name"], t["gate"]
            # A diagnostic exercise belongs on the implementation week, not the demo.
            direct = 5*(key in topics(name)) + 3*(key in topics(gate))
            if key in PRACTICE:
                pattern = PRACTICE[key][0]
                direct += 4*bool(re.search(pattern,name,re.I)) + 2*bool(re.search(pattern,gate,re.I))
            direct += int(key in topics(t.get("basis","")+" "+t.get("output","")))
            if re.search("面试|演示|答辩|录制",name):
                direct -= 3
            return direct
        task = max(tasks,key=relevance,default=None)
        if task and relevance(task)<=0:task=None
        result.append((key, task, weeks.get(task["id"]) if task else None))
    # Search for what the selected project actually uses before broad profile topics.
    linked=[v for v in result if v[1]]
    if tasks and linked:
        def priority(v):
            key,t,_=v
            name=t["name"]
            taught=key in topics(name)
            # Prefer explicit subject names over language inferred from a gate.
            primary=key in topics(route.get("name","")+" "+route.get("project",""))
            return (not (primary and taught),key not in SPECIALTIES,not taught,not primary,key not in PRACTICE)
        linked.sort(key=priority)
        if len(linked)>2 and linked[0][1]["id"]==linked[1][1]["id"]:
            alternate=next((v for v in linked[2:] if v[1]["id"]!=linked[0][1]["id"]),None)
            if alternate:return [linked[0],alternate]
        return linked[:2]
    return [] if tasks else result[:2]


_search_pause_until=0.0


@lru_cache(maxsize=24)
def download(url, query, window):
    """Bound public data and cache successful requests only. No redirects or user credentials."""
    global _search_pause_until
    if url==SEARCH and time.monotonic()<_search_pause_until:raise ValueError("GitHub 检索暂缓")
    params = dict(q=query, sort="stars", order="desc", per_page=8) if query else {}
    limit = 8_000_000 if url == INDEX else 1_500_000 if url==SEARCH else 600_000
    deadline = 32 if url == INDEX else 12
    with requests.Session() as session:
        session.trust_env = False
        with session.get(url, params=params, stream=True, timeout=(4, 18 if url == INDEX else 7),
                         allow_redirects=False, headers={"User-Agent": "JNIT-learning/1.0"}) as response:
            if url==SEARCH and response.status_code in (403,429):
                wait=response.headers.get("Retry-After","")
                _search_pause_until=time.monotonic()+max(60,int(wait) if wait.isdigit() and len(wait)<7 else 60)
            if response.status_code != 200:
                raise ValueError("HTTP " + str(response.status_code))
            buf = bytearray()
            start = time.monotonic()
            for block in response.iter_content(16384):
                buf.extend(block)
                check_stop()
                if len(buf)>limit:raise ValueError("响应超过容量限制")
                if time.monotonic()-start>deadline:raise ValueError("索引下载超时")
            payload = json.loads(buf)
            items = payload
            if url in (INDEX, SEARCH):
                items = payload.get("docs" if url == INDEX else "items") if isinstance(payload, dict) else None
            if not isinstance(items, list):
                raise ValueError("响应缺少目录")
            return [v for v in items if isinstance(v, dict)], datetime.now(timezone.utc).date().isoformat(), start


def project_kind(text):
    if re.search("完整工程|部署|工程化|项目架构|架构设计|生产环境|端到端", text):
        return "完整工程"
    if re.search("作品参考|作品集|面试展示|作品示例|参考成品|portfolio", text, re.I):
        return "作品参考"
    return "专项练习"


def project_query(topic, kind):
    if kind=="专项练习" and topic=="数据质量":return "data validation language:python"
    subject = TOPICS[topic][1].rsplit(" ",1)[0]
    if topic=="检索评测" and kind=="专项练习":return subject
    if kind=="完整工程":return subject+" application"
    if kind=="作品参考":return subject+" project"
    return TOPICS[topic][1]


def fetch(job):
    endpoint, key, *variant = job
    is_course = endpoint == INDEX
    query = (f"{project_query(key,variant[0])} in:name,description stars:>={MIN_STARS} archived:false fork:false"
             if endpoint == SEARCH else "")
    start = time.monotonic()
    tool = {INDEX: "csdiy_index", SEARCH: "github_repositories"}.get(endpoint, "github_contents")
    event = dict(tool=tool, query=query or key or "CS 自学指南课程索引", url=endpoint, product="L05",
                 group="课程与教程" if is_course else "实践示例", returned=0, eligible=0)
    rows = []
    try:
        rows, date, stamp = download(endpoint, query, int(time.time()//(21600 if is_course else 1800)))
        event.update(http_status=200, returned=len(rows), date=date, cached=stamp < start)
    except (ValueError, requests.RequestException, RecursionError) as exc:
        event["error"] = type(exc).__name__
        if str(exc) in ("响应超过容量限制","索引下载超时","响应缺少目录","GitHub 检索暂缓"):event["reason"]=str(exc)
        if str(exc).startswith("HTTP "):
            event["http_status"] = int(str(exc)[5:])
    event["seconds"] = round(time.monotonic()-start, 3)
    return rows, event


def plain(value):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(value or ""))).split())


def courses(rows, key):
    titles = {r.get("location"): plain(r.get("title")) for r in rows if isinstance(r.get("location"), str)}
    pattern = TOPICS[key][0]
    for r in rows:
        loc = r.get("location")
        if not isinstance(loc, str) or loc.startswith(("en/", "/", ".")) or ":" in loc or "#" not in loc:
            continue
        root = loc.split("#")[0]
        title = titles.get(root, "")
        chapter = plain(r.get("title"))
        url = urljoin("https://csdiy.wiki/", loc)
        if (not title or root.count("/") < 2 or not allowed(url, ["csdiy.wiki"])
                or urlsplit(url).hostname != "csdiy.wiki" or not url.startswith("https://")
                or chapter in ("课程资源", "资源汇总")):
            continue
        raw = r.get("text")
        if not isinstance(raw, str):
            continue
        text = plain(raw)
        section_hit=re.search(pattern,chapter,re.I)
        hit = re.search(pattern, text, re.I) or section_hit
        if not hit:
            continue
        # A language mentioned only in the prerequisite list is not taught content.
        body = plain(raw.split("</ul>", 1)[-1]) if "先修要求" in text or "编程语言" in text else text
        if not body:
            continue
        main = re.search(pattern, body, re.I)
        if key=="数据工程" and not re.search(r"数据管道|数据集成|数据仓库|数据工程|ETL|data engineering|data pipeline",title+" "+body,re.I):
            continue
        if section_hit and not main:
            body=chapter+" · "+body
            main=re.search(pattern,body,re.I)
        if not main and not re.search(pattern, title, re.I):
            continue
        passage = body if main else text
        hit_at = (main or hit).start()
        evidence = passage[max(0, hit_at-50):hit_at+105].strip()
        prereq = re.search(r"先修要求[：:](.{1,95}?)(?:编程语言|课程难度|预计学时|$)", text)
        duration = re.search(r"预计学时[：:]\s*\d+(?:\s*[-~至]\s*\d+)?\s*(?:小时|hours?)", text)
        if not relevant_specialty(key,title+" "+evidence):continue
        # Tooling used by the instructor to grade coursework is not course content.
        if key=="自动化测试" and not re.search(
                r"pytest|unittest|test.driven|测试驱动|测试方法|软件测试|(?:编写|设计|如何|学习|掌握).{0,12}(?:测试|用例)",
                title+" "+chapter+" "+evidence,re.I):continue
        if key=="SQL" and re.search(r"查询优化器|Parser|编译器|执行计划生成器",evidence,re.I) and not re.search(
                r"编写.{0,6}SQL|SQL.{0,6}(?:练习|查询实战)|窗口函数|聚合查询",evidence,re.I):continue
        score = (6*bool(section_hit) + 4*bool(re.search(pattern, title, re.I)) + bool(main)
                 + 2*bool(re.search("入门|数据清洗|错误处理|如何编写 SQL", body))
                 + bool(re.search("数据库系统|数据科学|编程入门", unquote(root)))
                 - 2*bool(re.search("不提供|没有提供|不涉及", evidence)))
        if key=="数据库系统":
            # Prefer transaction/concurrency material to research seminars on DBMS tuning.
            score+=5*bool(re.search(r"并发控制|事务|索引|transaction|concurrency control|locking", body, re.I))
            score-=4*bool(re.search(r"专题|讲座|special topics", title+" "+body,re.I))
        yield score, dict(url=url, title=title[:145], chapter=chapter[:100], quote=evidence,
                          prereq=prereq[1].strip() if prereq else "先修要求待核",
                          time_quote=duration[0] if duration else "", platform="csdiy.wiki",
                          language="中文", kind="课程整课预计投入")

def relevant_specialty(topic,text):
    """Require a matching operation, not a passing mention in another subject."""
    if topic=="数据库系统":
        return bool(re.search(r"database system|relational database|数据库系统|数据库内核|数据库管理|数据库原理|事务|transaction|query optim|存储引擎|innodb|索引优化",text,re.I))
    if topic=="数据质量":
        return bool(re.search(r"schema|dataframe|data.contract|tabular|data pipeline|data test|structured data|database|column|pandas|数据表|结构化数据|数据契约|字段|数据管道|列校验",text,re.I))
    if topic=="自动化测试":
        return (bool(re.search(r"pytest|unittest|unit test|测试用例|测试驱动|测试框架|测试自动化|自动化测试|编写测试",text,re.I))
                and not re.search(r"docstrings?|markdown files|documentation test",text,re.I))
    return True


def repositories(rows, key, kind="专项练习"):
    for r in rows:
        name, stars = r.get("full_name"), r.get("stargazers_count")
        if (not isinstance(name, str) or not re.fullmatch(r"[\w-]+/[\w.-]+", name) or name.split("/")[1] in (".", "..")
                or r.get("fork") or r.get("archived") or r.get("disabled") or r.get("private")
                or type(stars) != int or stars < MIN_STARS):
            continue
        url = "https://github.com/" + name
        if r.get("html_url") != url:
            continue
        desc = plain(r.get("description"))
        repo = name.split("/")[1].replace("-", " ").replace("_", " ")
        text = repo + " " + desc
        if len(desc) < 12 or re.search(r"awesome|interview.questions|roadmap|面试题|资源汇总|书单", text, re.I):
            continue
        topic = TOPICS[key][1].split()
        subject = " ".join(topic[:-1])
        match = re.compile(r"(?<![a-z])"+re.escape(subject)+r"(?![a-z])", re.I)
        if not relevant_specialty(key,repo+" "+desc[:230]):continue
        if key in SPECIALTIES:
            if not re.search(TOPICS[key][0],repo+" "+desc[:230],re.I):continue
            if key=="检索评测" and not re.search(r"evaluat|evals?|benchmark|recall@|评测|评估",repo+" "+desc[:230],re.I):continue
        elif not match.search(text):continue
        if key=="RAG" and not re.search(r"retriev|augment|vector|chatbot|LLM|question.answer|RAG pipeline|检索|问答",text,re.I):
            continue
        if kind=="专项练习" and key in ("Python","pandas","SQL"):
            # The language used to implement a project need not be what it teaches.
            specific = re.search(r"exercise|practice|challenge|练习|实训|习题",repo,re.I)
            intro = re.search(r"learn|beginner|入门|基础|101",repo+" "+desc,re.I)
            if not (specific or intro or re.search(
                    re.escape(subject)+r".{0,18}(?:exercises?|practice|challenges?)",desc,re.I)):
                continue
            if re.search(r"\b(book|textbook|algorithms|deep learning|machine learning|interview)\b",text,re.I):
                continue
        practical=key=="检索评测" and re.search(r"benchmark|dataset|metric|framework|评测",repo+" "+desc[:230],re.I)
        if key=="数据质量" and re.search("schema|dataframes?|tabular|pandas|data contract|data pipeline|data testing",text,re.I):
            practical=True
        if kind == "专项练习" and not practical and not re.search(r"exercise|project|example|tutorial|lab\b|practice|练习|实战|示例", text, re.I):
            continue
        if kind != "专项练习" and re.search(r"exercises?|collection of|list of|beginner projects|100 days",text,re.I):
            continue
        if kind == "完整工程" and not re.search(r"app|service|platform|system|api|服务|系统",text,re.I):
            continue
        if kind == "作品参考" and not re.search(r"project|demo|dashboard|analysis|portfolio|作品|项目",text,re.I):
            continue
        score = 3*bool(match.search(repo)) + bool(match.search(desc)) + bool(re.search(
            r"challenge|solutions|assignment|dataset|notebook|练习|作业", desc, re.I))
        license_id = (r.get("license") or {}).get("spdx_id") if isinstance(r.get("license"),dict) else None
        # A focused repository takes precedence over an unrelated high-star collection.
        focused = kind=="专项练习" and bool(re.search(r"exercise|practice|challenge|练习|实训",repo,re.I))
        yield (score >= 3, focused, score, stars), dict(title=name, url=url, quote=desc[:230], stars=stars,
            chapter="项目说明", platform="github.com", kind=kind,
            homepage=bool(r.get("homepage")), license=license_id or "未标明", pushed=str(r.get("pushed_at") or "")[:10], language=plain(r.get("language")) or "待核",
            prereq="先查看 README 的环境和许可要求", time_quote="")


def focus_terms(task):
    """Local-only match between concrete acceptance criteria and public section/file names."""
    if not task:return set()
    text=" ".join(str(task.get(k) or "") for k in ("name","gate","output"))
    return {w.casefold() for w in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}",text)
            if w.casefold() not in {"json","jsonl","csv","readme","html","txt","output","data","test","tests"}}


def locate(row,entries,indexed,task=None):
    """Use verified directory entries, no generated repository paths or arbitrary hosts."""
    if not row.get("topic") or row["topic"] not in TOPICS:return
    pattern=TOPICS[row["topic"]][0]
    terms=focus_terms(task)
    def safe(e):
        return bool(re.fullmatch(r"[\w][\w. -]{0,88}",str(e.get("name",""))))
    def rank(e):
        label=str(e.get("name","")).replace("_"," ")
        generic=bool(re.search("examples?|quickstart|tutorial|demo|notebook",label,re.I))
        hits=len(terms.intersection(re.findall(r"[a-z][a-z0-9]{2,}",label.casefold())))
        return (hits,bool(re.search(pattern,label,re.I)),generic,bool(re.search("examples?|tests?|demo|tutorial|exercise|practice|eval|quickstart|notebooks?|案例|示例|练习",label,re.I)))
    def files(rows):
        return [e for e in rows if e.get("type")=="file" and safe(e) and
                re.search(r"\.(py|ipynb|sql|js|ts|java|go|cpp|rs|scala|mdx?)$",e["name"],re.I)
                and not re.match(r"README|LICENSE|CONTRIBUTING|CHANGELOG|setup\.py$|conf\.py$|conftest\.py$|__init__\.py$",e["name"],re.I)]
    options=files(entries)
    dirs=[e for e in entries if e.get("type")=="dir" and safe(e) and any(rank(e))]
    strongest=max(map(rank,options),default=None)
    if dirs and (not strongest or max(map(rank,dirs))>strongest or not any(strongest[:2])):
        from urllib.parse import quote
        directory=max(dirs,key=rank)["name"]
        job=("https://api.github.com/repos/"+row["title"]+"/contents/"+quote(directory,safe=""),row["title"]+"/"+directory)
        children,event=fetch(job)
        indexed[job]=children,event
        options.extend(files(children))
    for item in sorted(options,key=rank,reverse=True):
        url=item.get("html_url") or ""
        prefix=row["url"].rstrip("/")+"/blob/"
        if not url.startswith(prefix):continue
        path=unquote(urlsplit(url).path)
        if ".." in path.split("/") or not path.endswith("/"+(item.get("path") or item["name"])):continue
        if not any(rank(item)) and not (row["topic"]=="Python" and item["name"].endswith((".py",".ipynb"))):continue
        row["match"]="验收相关文件名" if rank(item)[0] else "主题或示例文件名"
        row["file_url"]=url
        row["entries"]=[item.get("path") or item["name"]]
        row["chapter"]+=" · "+row["entries"][0]
        row["use"]="先核对 "+row["entries"][0]+" 中可迁移的部分。"+row["use"]
        return


def repo_entries(resources, indexed, tasks=None):
    """Read directory metadata only. Never download repository files or execute code."""
    jobs = {("https://api.github.com/repos/"+r["title"]+"/contents", r["title"]): r
            for r in resources if r["platform"] == "github.com"}
    if not jobs:
        return
    with ThreadPoolExecutor(max_workers=2) as pool:
        for job, (entries, event) in zip(jobs, pool.map(fetch, jobs)):
            indexed[job] = entries, event
            row = jobs[job]
            files = [str(v.get("name","")) for v in entries if v.get("type") in ("file","dir")]
            structure = " ".join(files)
            readme = bool(re.search(r"\breadme\b",structure,re.I))
            deployment = re.search(r"docker|compose|makefile|requirements|pyproject|package.json|pom.xml|go.mod",structure,re.I)
            modules = re.search(r"\b(src|app|server|backend|tests?|frontend|api|packages|lib)\b",structure,re.I)
            demo = re.search(r"\b(screenshots?|docs|demo|assets|notebooks?|images|examples?|dashboard|report)\b|\.ipynb|\.png|\.pdf", structure,re.I)
            row["signals"] = dict(readme=readme, deployment=bool(deployment), modules=bool(modules), demo=bool(demo))
            if ((row["kind"]=="完整工程" and not (readme and deployment and modules))
                    or (row["kind"]=="作品参考" and not (readme and (demo or row.get("homepage"))))):
                event["excluded"]="仓库根目录缺少可定位的工程或展示入口"
                row["excluded"]=True
                continue
            row["chapter"] += " · 最近推送 "+(row["pushed"] or "日期待核")+" · 许可 "+row["license"]
            names = [v["name"] for v in entries if v.get("type") in ("file", "dir")
                     and isinstance(v.get("name"), str) and re.fullmatch(r"[\w .&+-]{1,70}", v["name"])
                     and re.search(r"exercises?|projects?|examples?|practice|notebooks?|grouping|filtering|\.sql$|\.ipynb$|scripts|练习|案例", v["name"], re.I)]
            if names:
                event["eligible"] = len(names)
                event["entries"] = names[:3]
                row["entries"]=names[:3]
                row["use"] = "仓库入口　"+"、".join(names[:2])+"。"+row["use"]
            locate(row,entries,indexed,(tasks or {}).get(row.get("task_id")))


def catalog(model, plan, queries, ident, goal, hosts):
    needs = targets(plan, queries, goal)
    kinds = {k:project_kind((t["name"]+" "+t["output"]) if t else goal) for k,t,_ in needs}
    explicit = project_kind(goal)
    if explicit!="专项练习" and not re.search("专项练习|补练",goal):
        kinds = {k:explicit for k in kinds}
    jobs = []
    github_only = re.search(r"(?:只(?:要|用|从|看|查|找|搜)|仅(?:从|用|查|限))\s*github", goal, re.I)
    diy_only = re.search(r"(?:只(?:要|用|从|看|查|找|搜)|仅(?:从|用|查|限))\s*cs\s*(?:diy|自学指南)", goal, re.I)
    if needs and not github_only and (not hosts or allowed(INDEX, hosts)):
        jobs.append((INDEX, ""))
    if not diy_only and (not hosts or (allowed(SEARCH, hosts) and allowed("https://github.com/", hosts))):
        jobs.extend((SEARCH, key, kinds[key]) for key, _, _ in needs)
    trace = dict(queries=[], products=["L05"], selected=0, verified_sources=0, chars=0,
                 topics=[k for k, _, _ in needs], unmatched=[])
    check_stop()
    with ThreadPoolExecutor(max_workers=3) as pool:
        indexed = dict(zip(jobs, pool.map(fetch, jobs)))
    check_stop()
    # Search a prerequisite of this task when the specialized search has no eligible hit.
    if plan and not diy_only and any(j[0]==SEARCH for j in jobs):
        for key,t,w in list(needs):
            job=(SEARCH,key,kinds[key])
            if job in indexed and indexed[job][1].get("error"):continue
            if not t or job not in indexed or repositories(indexed[job][0],key,kinds[key]):continue
            focus=topics(t["name"]+" "+t["gate"]+" "+t.get("output",""))
            other=next((x for x in focus if x in PRACTICE and x not in kinds),None)
            if not other:continue
            kinds[other]=kinds[key]
            retry=(SEARCH,other,kinds[other])
            check_stop()
            indexed[retry]=fetch(retry)
            needs.append((other,t,w))
    resources, sources, used = [], [], set()
    for key, task, week in needs:
        for endpoint, label in ((INDEX, "CS 自学指南"), (SEARCH, "GitHub")):
            job = (INDEX,"") if endpoint==INDEX else (SEARCH,key,kinds[key])
            if job not in indexed:
                continue
            rows, event = indexed[job]
            options = courses(rows, key) if endpoint == INDEX else repositories(rows, key, kinds[key])
            def match_strength(v):
                if not task:return (0,v[0])
                evidence=v[1]["title"]+" "+v[1]["quote"]+" "+v[1].get("chapter","")
                named=set(topics(task["name"]+" "+task["gate"]))
                overlap=named.intersection(topics(evidence))
                exact=focus_terms(task).intersection(re.findall(r"[a-z][a-z0-9]{2,}",evidence.casefold()))
                return (3*len(overlap.intersection(SPECIALTIES))+len(overlap)+len(exact),v[0])
            best = max((v for v in options if v[1]["url"].split("#")[0] not in used),
                       key=match_strength, default=None)
            if not best:
                trace["unmatched"].append(label+" · "+key)
                continue
            row = best[1]
            used.add(row["url"].split("#")[0])
            event["eligible"] += 1
            rid = f"{ident}L05R{len(resources)+1}"
            date = event["date"]
            if endpoint == INDEX:
                row["match"]="课程概览" if row["chapter"] in ("课程简介","简介","课程介绍","概述") else "索引小节"
                section = f"CS 自学指南 · {row['chapter']} · {key}"
                goal_label = {"SQL":"SQL 查询与执行过程", "Python":"代码测试与错误处理",
                              "pandas":"数据清洗与表格操作"}.get(key,key)
                action = "选读与"+goal_label+"相关的部分，记录一个能迁移到作品的做法"
            else:
                section = f"GitHub · {row['kind']} · {row['stars']:,} ★（{date}）· {key}"
                action = {"专项练习":"先独立实现一道题，对照仓库复核差异",
                          "完整工程":"阅读 README 和部署配置，画出模块调用链，在自己的项目复现一处接口并补回归测试",
                          "作品参考":"对照展示入口提炼一个设计，使用自己的数据改造作品并录制前后对照演示"}[row["kind"]]
            if task:
                practice = task["gate"] if endpoint == SEARCH else ""
                use = f"第{week}周 {task['id']} {task['name']}。{action}。"
                if practice:
                    use += practice+"。"
                use += "提交"+task["output"]
                alternative = "本地验收　"+task["gate"]
            else:
                practice = PRACTICE.get(key, ("", "保留一组输入、预期和实际输出"))[1]
                use = f"{key} 补练。{action}。{practice}。"
                alternative = "用已有样例增加一个边界输入，手算后核对结果。"
            if row["time_quote"]:
                section += " · 整课"+row["time_quote"]+"（仅选读）"
            row.update(topic=key, task_id=task["id"] if task else "", id=rid, chapter=section, use=use[:280], date=date, fee="未核实",
                       alternative=alternative[:250], hours=None)
            sources.append(dict(id=rid, title=row["title"], url=row["url"], date=date,
                                text=row["quote"], kind=label))
            resources.append(row)
    check_stop()
    repo_entries(resources, indexed,{t["id"]:t for _,t,_ in needs if t})
    for r in resources:
        if r.get("excluded"):
            trace["unmatched"].append(r["kind"]+" · "+r["topic"])
    resources = [r for r in resources if not r.get("excluded")]
    sources = [s for s in sources if any(r["id"]==s["id"] for r in resources)]
    check_stop()
    for _, event in indexed.values():
        trace["queries"].append(event)
        if not event.get("cached"):
            model.calls.append(event.copy())
    trace.update(selected=len(resources), verified_sources=len(resources),
                 chars=sum(len(s["text"]) for s in sources),
                 stop="按能力匹配公开课程和项目摘要" if resources else "没有足够相关的课程或项目摘要")
    return resources, sources, trace
