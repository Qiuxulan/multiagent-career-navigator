"""Bounded, question-independent coverage of the user's different experiences."""
import re
import posixpath
from collections import defaultdict
from itertools import zip_longest
from pathlib import PurePosixPath
from .context import window
from .privacy import public_candidate

CONTAINERS={"project","projects","课程","courses","资料","materials","documents"}


def unit(row):
    path=str(row.get("_overview_path") or row.get("relative_path") or row["path"]).replace("\\","/")
    parts=path.strip("/").split("/")
    if len(parts)>=2 and parts[0].lower() in CONTAINERS:
        label="/".join(parts[:2])
    else:
        label=parts[0]
    return row.get("material_id"),label


def priority(row):
    name=PurePosixPath(row.get("relative_path") or row["path"]).name.lower()
    # Reports and notebooks contain work; syllabi and draft plans remain secondary.
    draft=bool(re.search("大纲|syllabus|初期|计划书|草稿",row["path"],re.I))
    document=PurePosixPath(name).suffix in (".md",".txt",".pdf",".docx",".rst")
    weight=0 if document and re.search("简历|resume|实验报告|论文|report|readme",name,re.I) else 1 if re.search("总结|实验|ipynb",name,re.I) else 2
    return draft,weight,len(PurePosixPath(row["path"]).parts),row["path"]


def representatives(files,limit):
    groups=defaultdict(list)
    sources=defaultdict(list)
    for row in files:sources[row.get("material_id")].append(row)
    for rows in sources.values():
        paths=[str(r.get("relative_path") or r["path"]).replace("\\","/") for r in rows]
        common=posixpath.commonpath([posixpath.dirname(p) or "." for p in paths])
        marker=any(posixpath.dirname(p)==common and re.search(r"(?i)^readme|^pyproject\.toml$|^package\.json$",posixpath.basename(p)) for p in paths)
        for row,path in zip(rows,paths):
            row["_overview_path"]=path[len(common)+1:] if common not in ("", ".") and not marker else path
    for row in files:
        if public_candidate(row) and not row.get("reference_only") and not row.get("failed"):
            groups[unit(row)].append(row)
    by_source=defaultdict(list)
    for key,values in groups.items():
        by_source[key[0]].append((key,sorted(values,key=priority)))
    # Each attachment gets a turn, then each independent course/project gets a turn.
    sequences=[]
    for values in by_source.values():
        values.sort(key=lambda pair:priority(pair[1][0]))
        sequences.append([rows for _,rows in values])
    grouped=[rows for part in zip_longest(*sequences) for rows in part if rows]
    return [row for part in zip_longest(*grouped) for row in part if row][:limit]


def excerpts(index,limits,names,trace):
    files=representatives(index.files,len(index.files))
    lookup={r["id"]:(r,idx) for r,idx in index.entries if idx}
    selected=[];seen=set();budget=limits.evidence_chars
    count=min(limits.source_limit,24)
    # Technical content anchors avoid navigation/title-only openings without a career lexicon.
    terms=["摘要","abstract","实验","方法","实现","课程","项目简介","功能","结果","学习","overview","installation","仓库","repositories"]
    for f in files:
        if len(selected)>=count or budget<160:break
        key=unit(f)
        if key in seen or f.get("reference_only"):continue
        resource,idx=lookup[f["material_id"]]
        if not f.get("revision"):continue
        candidates=[]
        for raw in idx.candidate_passages([f["relative_path"]],max_per_file=4):
            source=index.annotate(raw,resource)
            piece=window(source,terms,max(160,min(1000,budget//max(1,count-len(selected)))))
            if not public_candidate(piece) or len(piece["text"].strip())<4:continue
            score=sum(min(piece["text"].lower().count(w),2) for w in terms)
            score-=5*bool(re.search("skip to content|navigation menu|sign in",piece["text"][:180],re.I))
            candidates.append((score,piece))
        if not candidates:continue
        piece=max(candidates,key=lambda p:p[0])[1]
        selected.append(piece);seen.add(key);budget-=len(piece["text"])
    all_units={unit(f) for f in index.files if public_candidate(f) and not f.get("reference_only")}
    trace["overview_coverage"]=dict(discovered=len(index.files),units=len(all_units),covered=len(seen),
        evidence_files=[p.get("display_path",p["path"]) for p in selected],
        uncovered=[dict(material_id=k[0],path=k[1]) for k in sorted(all_units-seen,key=str)],
        parsed=sum(bool(f.get("revision")) for f in index.files))
    return selected
