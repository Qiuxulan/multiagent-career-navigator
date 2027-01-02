"""Small evidence-linked notes. Neither handoffs nor fixed speaking obligations."""
from .capabilities import live
from .proof import P,J,I,L

PROMPT="""
你可以向有相关判断的其他顾问提供证据。若新发现足以影响他人的排序、作品、风险或能力判断，填 impacts 数组，每项 owner 为受影响顾问，ref 为本轮有效判断的编号，effect 为具体建议和可能改变的决定。没有实质影响时留空。行业研判仅供参考，区分正式证据与作者意见。对收到的影响建议或行业研判如确实评估过，填 responses，每项 ref 用收到的原编号，decision 用采纳、维持、暂缓之一，reason 说明结合事实做出的取舍。不要捏造争议或声称未落地的任务变动。
"""


def pending(c,owner=None):
    if not c or not hasattr(c,"graph"):return []
    notes={}
    for a in c.artifacts:
        if a.get("branch"):continue
        for row in a.get("impacts",[]):
            if (not owner or row["owner"]==owner) and live(c.graph,row["ref"]):
                notes[(row["owner"],row["ref"])]=row
        for row in a.get("responses",[]):
            notes.pop((a["role"],row["ref"]),None)
    return list(notes.values())[-6:]


def capture(a,rows,received,response):
    own={f["id"]:f for f in rows if f.get("id") and f.get("state") in ("supported","assumed")}
    available={v["ref"] for v in received}
    for field in ("impacts","responses"):
        items=response.get(field)
        if not isinstance(items,list):continue
        for row in items[:3]:
            if not isinstance(row,dict) or not isinstance(row.get("ref"),str):continue
            ref=row["ref"]
            if field=="impacts":
                owner=row.get("owner")
                effect=row.get("effect")
                if (owner in (P,J,I,L) and owner!=a["role"] and ref in own and
                    isinstance(effect,str) and effect.strip()):
                    a.setdefault(field,[]).append(dict(owner=owner,source=a["role"],ref=ref,
                        fact=own[ref]["statement"][:170],effect=effect[:180]))
            elif ref in available and row.get("decision") in ("采纳","维持","暂缓") and isinstance(row.get("reason"),str) and row["reason"].strip():
                a.setdefault(field,[]).append(dict(ref=ref,decision=row["decision"],reason=row["reason"][:180]))

def outlook_context(c):
    """Preserve the latest verified advice and its caveats for open decisions."""
    if not c or not hasattr(c,"graph"):return {}
    for a in reversed(c.artifacts):
        review=a.get("outlook")
        if not review or a.get("branch"):continue
        refs=set(review.get("refs",[])) | set(review.get("opinions",[]))
        rows=[f for f in a.get("findings",[]) if f.get("state")=="supported"
              and not f.get("quarantined") and live(c.graph,f["id"]) and refs.intersection(f.get("evidence_refs",[]))]
        if refs and refs.issubset({r for f in rows for r in f["evidence_refs"]}):
            return dict(source=a["id"],advice=review.get("advice",""),limit=review.get("reason",""),
                        evidence={f["id"]:f["statement"][:112] for f in rows[:10]})
    return {}
