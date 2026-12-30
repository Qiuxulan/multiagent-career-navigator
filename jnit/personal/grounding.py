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
