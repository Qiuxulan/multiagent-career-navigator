"""Only validated individual findings may supply the public recommendation."""

import re

REF = re.compile(r"(?<![a-zA-Z0-9])A\d+F\d+\b", re.ASCII)
BLOCKED = {"superseded", "withdrawn", "unverified"}
FINAL = {"finalize_recommendation", "feedback_impact", "revise_candidates"}


def is_final_artifact(a):
    """Distinguish published final synthesis from intermediate peer-reconciliation revise_candidates."""
    return (bool(a) and a.get("intent") in FINAL and not a.get("reconciled") and not a.get("local_update")
            and (a.get("intent")!="feedback_impact" or bool(a.get("council"))))


def admissible(graph, ref):
    node = graph.nodes.get(ref, {})
    return (
        node.get("kind") == "judgment"
        and node.get("state") not in BLOCKED
        and not node.get("held")
        and bool(graph.trace(ref))
    )


def project_recommendation(graph, artifact):
    # Never publish a second, unvalidated narrative in parallel to structured conclusions.
    rows = []
    denied = []
    for f in artifact.get("findings", []):
        refs = list(
            dict.fromkeys(f.get("evidence_refs", []) + REF.findall(f["statement"]))
        )
        # Authorized conditions qualify the recommendation but do not prove an external fact.
        supporting = [r for r in refs if graph.nodes.get(r,{}).get("kind") not in ("constraint","boundary")]
        if f.get("quarantined") or not supporting or not all(admissible(graph, r) for r in supporting):
            denied.append(f["id"])
            f.update(state="superseded", replaced_by="未采用")
            graph.nodes[f["id"]].update(
                held=True,
                state="withdrawn",
                disposition="未采用",
                relation="缺少有效判断",
            )
            continue
        f.update(evidence_refs=refs)
        graph.nodes[f["id"]]["refs"] = refs
        rows.append((f["statement"], refs))
    if denied:
        artifact.setdefault("unresolved", []).append(
            "以下判断缺少有效引用，未纳入推荐 " + "、".join(denied)
        )
    artifact["publication"] = dict(omitted=denied, used=[refs for _, refs in rows])
    if not rows:
        artifact.update(
            status="partial", brief="暂无完整证据支持推荐，需补充可核查的判断。"
        )
        return artifact["brief"]
    artifact["brief"] = rows[0][0][:180]
    return "\n".join("- " + s + " （" + "、".join(refs) + "）" for s, refs in rows)


def separate_observation(c, artifact, f, node):
    """Retain the matched text separately; do not erase it when retiring an interpretation."""
    source = node.get("source")
    if not source or not node.get("quote") or not node.get("missing"):
        return
    quote = node["quote"]
    ident = f["id"] + "Q"
    title = c.graph.pages[source].get("title") or "原文"
    single = dict(
        id=ident,
        state="supported",
        product=f.get("product"),
        statement=title[:65] + "原文记载「" + quote + "」",
        evidence_refs=[source],
        quote=quote,
        relation="支持",
        disposition="仅保留直接原文",
    )
    artifact["findings"].append(single)
    c.graph.nodes[ident] = dict(
        id=ident,
        role=artifact["role"],
        kind="judgment",
        state="supported",
        product=f.get("product"),
        statement=single["statement"],
        quote=quote,
        source=source,
        version=node["version"],
        refs=[source],
        relation="支持",
        disposition="仅保留直接原文",
        turn=node["turn"],
        split_from=f["id"],
    )
    c.refs.add(ident)
    c.ref_owner[ident] = artifact["role"]
    node["retained"] = ident
