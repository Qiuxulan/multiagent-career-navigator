"""Recover from durable public trial logs, without calling a provider for completed turns."""

from copy import deepcopy


def restore(c, channel, model, previous, result):
    old = deepcopy(previous)
    ledger = old["coordination"]
    if (
        old["goal"] != c.goal
        or c.policy != ledger["policy"]
        or old["status"] != "error"
    ):
        raise ValueError("只能恢复同一问题、同一调度策略的中断记录")
    if model.calls:
        raise ValueError("恢复需使用本场新建的调用记录")
    model.calls.extend(old["calls"])
    result.update(turns=old["turns"], attempts=old["attempts"])
    c.tasks = {t["id"]: t for t in ledger["tasks"]}
    c.artifacts = ledger["artifacts"]
    for attr in ("decisions", "failures", "rejected", "proposals", "slots"):
        setattr(c, attr, ledger[attr])
    c.cursor = len(c.slots)
    g = c.graph
    ev = ledger["evidence"]
    g.nodes = ev["nodes"]
    g.events = [g.nodes[row["id"]] for row in ev["observations"]]
    g.reviews = ev["peer_reviews"]
    g.checked = {r for v in g.reviews for r in v["inspected"]}
    g.issues = ev["issues"]
    g.changes = ev["changes"]
    g.turn = len(c.artifacts)
    g.epoch = len(g.events) + sum(
        a["intent"] == "feedback_reschedule" for a in c.artifacts
    )
    for v in g.events:
        for r, p in zip(v["refs"], getattr(model, "snapshot", {}).get("X", [])):
            g.pages[r] = dict(p, id=r)
    c.managed = bool(
        c.artifacts
        and c.artifacts[0].get("role") == "个人分析"
        and isinstance(c.artifacts[0].get("planning_context"), dict)
    )
    for t, a in zip(result["turns"], c.artifacts, strict=True):
        if t["artifact"]["id"] != a["id"]:
            raise ValueError("产物顺序与检查点不一致")
        t["artifact"] = a
        c.context.update(a.get("planning_context") or {})
        for p in a.get("sources", []) + t.get("personal", {}).get("sources", []):
            if p.get("id") and p.get("text"):
                g.pages[p["id"]] = p
            if p.get("id"):
                c.ref_owner[p["id"]] = a["role"]
    for r, n in g.nodes.items():
        if n["state"] not in ("superseded", "withdrawn"):
            c.refs.add(r)
            if n.get("role"):
                c.ref_owner[r] = n["role"]
    for t in c.tasks.values():
        c.seen.add(
            (
                t["intent"],
                " ".join(t["question"].casefold().split()),
                tuple(sorted(t["basis_refs"])),
            ) + ((tuple((k,repr(t["search_constraints"][k])) for k in sorted(t["search_constraints"])),)
                 if t.get("search_constraints") else ())
        )
    if channel:
        channel.restore_public(old)
        channel.sealed = False
        for e in channel.receipts:
            if e["kind"] != "question":
                channel.public.append(
                    dict(key=e["id"], role=e["owner"], text=e["text"])
                )
    if getattr(c, "cooperative", False):
        # Carry over discussion counters and the latest valid user context as well as tasks.
        last = next((v for v in reversed(result["turns"]) if not v.get("receipt_only")), None)
        if last:
            c.group_no = last.get("discussion_turn", 0)
            c.previous = last.get("speaker", last["role"])
            c.previous_event = last.get("dispatch", {}).get("event")
        if channel:
            channel.anchor = len(c.artifacts)
    task = c.tasks[old["attempts"][-1]["task_id"]]
    if task["status"] != "failed":
        raise ValueError("无可恢复的失败任务")
    task["status"] = "running"
    c.decisions.append(
        dict(
            selected=task["id"],
            candidates=[task["id"]],
            role=task["role"],
            question=task["question"],
            trigger=task["trigger"],
            method="checkpoint",
            priority=task["priority"],
            basis_refs=task["basis_refs"],
            reason="服务中断后恢复同一任务，保留前序产物及调用",
        )
    )
    return task
