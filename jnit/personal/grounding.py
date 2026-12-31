"""Keep citations verbatim and rank reviewed claims by question coverage."""
import re
from .index import tokens

_ATOMS = re.compile(r'[a-zA-Z0-9_]+(?:\.[0-9]+)?')
_STOP = {'项目','是否','请核','核查','材料','判断','问题','说明','以及','如何','哪些','提供','个人','要求','结果'}

def recover(text, quote):
    """Only tolerate whitespace. Never rewrite numbers, join identifiers or guess a position."""
    if not isinstance(quote, str) or len(quote.strip()) < 4:
        return None
    if quote in text:
        return quote
    positions = [i for i,c in enumerate(text) if not c.isspace()]
    corpus = ''.join(text[i] for i in positions)
    key = ''.join(quote.split())
    pos = corpus.find(key)
    if len(key)<4 or pos<0 or corpus.find(key,pos+1)>=0:
        return None
    start, end = positions[pos], positions[pos+len(key)-1]+1
    original = text[start:end]
    if _ATOMS.findall(original)!=_ATOMS.findall(quote):
        return None
    if (start and original[0].isdigit() and text[start-1].isdigit()) or (
            end<len(text) and original[-1].isdigit() and text[end].isdigit()):
        return None
    return original


def prepare_claims(items, available, trace):
    """Restore original spans before review. Ignore all model-supplied validation flags."""
    result = []
    for c in items[:8]:
        if not isinstance(c,dict) or not isinstance(c.get('source'),str) or not isinstance(c.get('fact'),str):
            continue
        c = dict(c)
        src = available.get(c['source'],{})
        original = recover(src.get('text',''), c.get('quote'))
        if original and original!=c['quote']:
            c['quote'] = original
            trace['quotes_restored'] = trace.get('quotes_restored',0)+1
        c.pop('_review',None)
        result.append(c)
    return result


def provenance(source, c):
    basis = c.get('basis')
    if source.get('reference_only') or '待核对' in source.get('display_path',''):
        return '参考资料'
    if source.get('kind')=='self_report':
        return '用户自述'
    if re.match(r'https?://(?:www\.)?github\.com/',source.get('url') or '',re.I) and basis=='material' and c.get("scope")!="contribution":
        return '公开仓库记录'
    if source.get('category')=='profile' or '简历' in source.get('display_path',''):
        return '简历自述'
    if basis=='paper_authorship':
        return '论文署名'
    if basis=='self_report':
        return '材料自述'
    if basis=='course_assumption':
        return '课程掌握约定'
    if basis=='project_assumption':
        return '项目参与约定'
    if re.search(r'队友|其他成员|组员|团队共同',c.get('fact','')):
        return '团队分工'
    if c.get('scope')=='contribution':
        return '本人分工' if re.search(r'本人|我负责|我实现|我设计|我专门|我的工作', c.get('quote','')) else '分工待核实'
    if source.get('category')=='course':
        return '课程材料'
    return '项目或团队结果' if source.get('category')=='project' else '材料事实'


def facets(task):
    parts = [set(tokens(s))-_STOP for s in re.split(r'[，。；、？！?,;\n]|以及|并且|同时|与|和',task)]
    return [p for p in parts if p][:12]


def rank_claims(items, available, task, limit, *, diversify=False):
    """Greedy marginal query coverage, then evidence quality and source diversity."""
    groups = facets(task)
    asked = set().union(*groups)
    remaining, selected, covered, seen, paths = [], [], set(), set(), set()
    for c in items:
        if not isinstance(c,dict) or not c.get('fact') or c['fact'] in seen:
            continue
        source = available.get(c['source'],{})
        quote = c.get('quote')
        if not isinstance(quote,str) or len(quote.strip())<4 or quote not in source.get('text',''):
            continue
        basis = c.get('basis','material')
        if basis in ('course_assumption','project_assumption') and (
                not source.get('allow_assumptions',True) or source.get('category')!=basis.split('_')[0]):
            continue
        if provenance(source,c)=='参考资料' and (c.get('scope')=='contribution' or basis in ('project_assumption','course_assumption')):
            continue
        words = set(tokens(c['fact']+' '+quote)) & asked
        remaining.append((c,source,words))
        seen.add(c['fact'])
    folders=set()
    def project(s):
        path=str(s.get("relative_path") or s.get("path") or "").replace("\\","/").strip("/")
        parts=path.split("/")
        return (s.get("material_id"),next((part for part in parts if re.search(r"项目|课程",part)),parts[-2] if len(parts)>1 else path))
    while remaining and len(selected)<limit:
        def score(row):
            c,s,words = row
            gain = sum(len(g & (words-covered))/len(g) for g in groups)
            if diversify and s.get("category")=="project" and project(s) not in folders:
                gain+=.32 if words or re.search("实现|指标|数据|评测|对照|测试",c["fact"]) else 0
            return (s.get('kind')!='self_report', c.get('status')!='pending',
                    gain + .25*(s.get('path') not in paths) + .06*len(words-covered),
                    c.get('status','supported')=='supported',len(words))
        i = max(range(len(remaining)),key=lambda j:score(remaining[j]))
        c,s,words = remaining.pop(i)
        selected.append(c)
        covered.update(words)
        folders.add(project(s))
        paths.add(s.get('path'))
    return selected


def prior_claims(claims, dispatch, history, task):
    """Resolve challenges through artifact/finding IDs, even for older judgments."""
    refs = set(dispatch.get('basis_refs') or [])
    for artifact in reversed((history.get('协作状态') or {}).get('artifacts',[])):
        for finding in artifact.get('findings',[]):
            if artifact.get('id') in refs or finding.get('id') in refs:
                refs.update(finding.get('evidence_refs',[]))
    active = [c for c in reversed(claims) if c['status']!='superseded' and
              (c['status']!='stale' or c['id'] in refs or dispatch.get('intent')=='revise_profile')]
    words = set(tokens(task))-_STOP
    def score(c):
        return (c['id'] in refs or c['source'] in refs,len(words.intersection(tokens(c['fact']))))
    return sorted(active,key=score,reverse=True)[:8]


# A literal technical term supports a topic in the material, never authorship or mastery.
_TOPIC = re.compile(
    r"\b(?:sql|python|java|spark|hive|pandas|etl|mysql|redis|fastapi|docker|rag|"
    r"row_number|dense_rank|group by|left join|select|pytest|pytorch)\b|"
    r"窗口函数|查询工具|数据契约|数据清洗|数据分析|数据开发|数据采集|去重|"
    r"指标口径|数据仓库|可视化|机器学习|检索增强|模型训练|单元测试|推荐系统",
    re.I | re.ASCII,
)


def material_observations(ranked, sources):
    """Preserve the inference. Add at most one narrower quoted observation per kind."""
    found = {}
    for c in ranked:
        src = sources.get(c.get("source"), {})
        kind = src.get("category")
        if (kind not in ("project", "course") or kind in found
                or src.get("kind") != "local_file" or src.get("reference_only")
                or c.get("status") != "inferred" or c.get("scope") not in ("project", "exposure")
                or c.get("basis") not in ("material", "course_assumption", "project_assumption")
                or provenance(src, c) in ("参考资料", "材料自述", "简历自述", "团队分工")):
            continue
        quote = c.get("quote")
        if not isinstance(quote, str) or len(quote.strip()) < 4 or quote not in src.get("text", ""):
            continue
        topics = list(dict.fromkeys(m.group() for m in _TOPIC.finditer(quote)))[:3]
        if not topics:
            continue
        label = "课程材料" if kind == "course" else "项目材料"
        found[kind] = dict(source=c["source"], quote=quote, status="supported", basis="material",
                           dimension="知识" if kind == "course" else "项目经历",
                           scope="exposure" if kind == "course" else "project",
                           fact=label+"中提到“"+"、".join(topics)+"”，可据此安排技能验证。",
                           limitation="只确认原文出现的主题，个人分工和掌握程度需另行核验。")
    return list(found.values())


def structural_observations(sources, task):
    """Read only exact syntax from already selected windows when no usable fact survived."""
    if not re.search(r"SQL|数据|开发|代码|编程|实现|工程|算法|清洗|Python|项目", task, re.I):
        return []
    found = {}
    for ident, src in sources.items():
        kind = src.get("category")
        if (kind not in ("project", "course") or src.get("kind") != "local_file"
                or src.get("reference_only") or provenance(src, {}) in ("参考资料", "简历自述")
                or kind in found):
            continue
        name = str(src.get("path","")).lower()
        for line in src.get("text","").splitlines():
            quote = line.strip()
            if not 8 <= len(quote) <= 150:
                continue
            signature = re.fullmatch(r"(?:async\s+)?def\s+([a-zA-Z]\w{1,60})\([^()]*\)(?:\s*->\s*[^:]+)?:", quote)
            window = re.match(r"(row_number|dense_rank|rank|lag|lead)\s*\(\s*\)",quote,re.I)
            if signature and name.endswith(".py"):
                fact = f"包含 Python 函数 {signature[1]} 的定义"
            elif window and re.search("SQL|数据|清洗|开发",task,re.I):
                fact = f"列出了 SQL 窗口函数 {window[1]} 的写法"
            elif re.match(r"select\s+(?:distinct\s+)?[\w*.]+(?:\s*,|\s+from\b)",quote,re.I):
                fact = "包含 SQL 查询语句片段"
            else:
                continue
            found[kind] = dict(source=ident, quote=quote, status="supported", basis="material",
                               dimension="知识" if kind=="course" else "项目经历",
                               scope="exposure" if kind=="course" else "project",
                               fact=("课程材料" if kind=="course" else "项目材料")+fact+"。",
                               limitation="仅证明原文中的写法，不证明运行结果、作者身份或熟练程度。")
            break
    return list(found.values())
