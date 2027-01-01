"""Build small, verbatim evidence windows without sending the entire session to the model."""
import hashlib
import json
import re
from collections import Counter
from pathlib import PurePosixPath
from .index import tokens
from .structure import CODE, sections
from .grounding import facets


def short(value, size):
    value = str(value)
    return value if len(value) <= size else value[:size//2] + '…' + value[-(size//2-1):]


def compact_source(source):
    keys = ('category', 'kind', 'allow_assumptions', 'reference_only', 'page', 'text','structure','csv_stats')
    item = {k: source[k] for k in keys if k in source}
    item['file'] = short(source.get('display_path', source['path']), 110)
    if 'authorship' in source:
        item['authorship'] = {'matches': source['authorship'].get('matches', [])[:3]}
    return item


def window(source, terms, size):
    """Crop to a contiguous substring and adjust the line span, never splice two quotes."""
    text = source['text']
    if len(text) <= size:
        return source
    lower = text.lower()
    hits = [(term, lower.find(term)) for term in terms]
    positions = [(term, pos) for term, pos in hits if pos >= 0]
    # Prefer the densest query match to a generic term near the beginning.
    anchor = max((p for _, p in positions), default=0, key=lambda p: sum(
        min(12, len(word)) for word, pos in positions if p-size//3 <= pos < p+size*2//3))
    offset = max(0, min(anchor-size//3, len(text)-size))
    # Keep short source lines intact when a crop would cut a declaration in half.
    if offset and source.get('path', '').endswith(('.py', '.js', '.ts', '.java', '.cpp', '.c')):
        start_of_line = text.rfind('\n', 0, offset) + 1
        if offset-start_of_line <= 60 and anchor < start_of_line+size:
            offset = start_of_line
    excerpt = text[offset:offset+size]
    start = source['start'] + text.count('\n', 0, offset)
    suffix = hashlib.sha256(f'{offset}:{len(excerpt)}'.encode()).hexdigest()[:10]
    return dict(source, id=source['id']+'W'+suffix, passage_id=source['id'], offset=offset,
                start=start, end=start+excerpt.count('\n'), text=excerpt, truncated=True)


def select(items, queries, limits, overview, names=''):
    budget = limits.evidence_chars if overview else min(limits.evidence_chars, limits.focused_chars)
    count = min(limits.source_limit, 16 if overview else 4)
    terms = list(dict.fromkeys(tokens(' '.join(queries))))[:64]
    seen, originals, used, selected = set(), set(), Counter(), []
    for item in items:
        if len(selected) >= count or budget <= 0:
            break
        if used[item['path']] >= limits.per_file:
            continue
        # A shorter remaining budget must not disguise a duplicate as new evidence.
        original = re.sub(r'\s+', '', item['text'])
        if original in originals:
            continue
        words = terms
        if item.get('page') and names:
            words = [a.strip().lower() for a in re.split(r'[,，;；\n]', names) if a.strip()] or terms
        piece = window(item, words, min(budget, max(240, min(700, budget // max(1, count-len(selected)))) if overview else 1100))
        fingerprint = re.sub(r'\s+', '', piece['text'])
        if not fingerprint or fingerprint in seen:
            continue
        originals.add(original)
        seen.add(fingerprint)
        if not selected:
            first_source = item
        selected.append(piece)
        used[item['path']] += 1
        budget -= len(piece['text'])
    if not overview and len(selected) == 1 and count > 1 and limits.per_file > 1:
        # An explicitly named source file may define helpers before the best matching
        # function. Use a spare slot for the non-overlapping preamble of that file.
        path = PurePosixPath(first_source['path'])
        room = min(budget, 1100, selected[0].get('offset', 0))
        if (room >= 80 and first_source.get('start') == 1 and not first_source.get('passage_id')
                and path.suffix.lower() in {'.py', '.js', '.ts', '.java', '.cpp', '.c', '.go', '.rs'}
                and path.name.lower() in ' '.join(queries).lower()):
            head = window(first_source, [], room)
            if head['text'].strip() and re.sub(r'\s+', '', head['text']) not in seen:
                selected.append(head)
    return selected


def deep_windows(index, existing, queries, limits, *, supplement=False):
    """Rescore only indexed spans of already selected files. No unrestricted file reads."""
    terms=set().union(*facets(' '.join(queries)))
    if not terms:
        return []
    candidates=[]
    for source in index.spans(existing):
        if source['path'].lower().endswith('.csv'):
            continue
        for score,piece in sections(source,terms,min(1100,limits.focused_chars)):
            if not supplement and piece['structure']=='lines' and score<5:
                continue
            if supplement and any(overlaps(piece,s) for s in existing):
                continue
            candidates.append((score,piece))
    chosen=[]
    for _,piece in sorted(candidates,key=lambda row:-row[0]):
        if any(overlaps(piece,s) for s in chosen):
            continue
        chosen.append(piece)
        if len(chosen)>=4:
            break
    return chosen


def overlaps(piece, old):
    if piece['path']!=old['path'] or piece.get('page')!=old.get('page'):
        return False
    if piece['text'] in old['text']:
        return True
    common=min(piece['end'],old['end'])-max(piece['start'],old['start'])+1
    return common>.70*(piece['end']-piece['start']+1)


def merge_windows(existing, fresh, used, task, limits, overview):
    """Protect already used evidence, tables and complementary sections, within one shared budget."""
    count=min(limits.source_limit,16 if overview else 4)
    budget=limits.evidence_chars if overview else min(limits.evidence_chars,limits.focused_chars)
    asked=set().union(*facets(task))
    chosen,covered,by_file=[],set(),Counter()
    pool=[]
    for rows,new in [(existing,False),(fresh,True)]:
        for i,p in enumerate(rows):
            text=p['text']
            words=asked.intersection(tokens(text))
            priority=(3 if p['id'] in used else 0)+(1 if new else 0)
            priority+=2 if p.get('structure') in ('table','function') else 0
            priority+=2 if re.search(r'→|选优|随机种子|验收顺序',text) else 0
            priority+=min(1.5,len(re.findall(r'\d+\.\d+',text))*.15)
            priority+=.8 if p.get('structure')=='lines' else 0
            if not new and p.get('structure'):
                priority+=2.5 if p['structure']=='lines' else 1
                if p['structure']=='table' and text.count('±')>=2:
                    priority+=4
                if PurePosixPath(p['path']).suffix.lower() in CODE and any(
                        re.search(r'\b'+re.escape(term)+r'\s*\(',text,re.I)
                        for term in words if term.isascii()):
                    priority+=3
            if new and not (words-set().union(*(asked.intersection(tokens(s['text'])) for s in existing if s['path']==p['path']))):
                priority-=2
            pool.append((p,words,priority-.25*i))
    while pool and len(chosen)<count:
        def score(row):
            p,w,base=row
            return (not (overview and p.get('reference_only')),base+len(w-covered)*.7+len(w)*.2+
                    (1.2 if by_file[p['path']]==0 else 0))
        i=max(range(len(pool)),key=lambda j:score(pool[j]))
        p,w,_=pool.pop(i)
        if (by_file[p['path']]>=limits.per_file or len(p['text'])>budget
                or any(overlaps(p,s) or p['text']==s['text'] for s in chosen)):
            continue
        chosen.append(p)
        by_file[p['path']]+=1
        budget-=len(p['text'])
        covered.update(w)
    return chosen


def ask(model, stage, prompt, data, trace):
    n = len(prompt) + len(json.dumps(data, ensure_ascii=False, separators=(',', ':')))
    trace['requests'].append(dict(stage=stage, input_chars=n))
    if hasattr(model, 'ask_personal'):
        return model.ask_personal(stage, prompt, data)
    return model.ask(prompt, data)
