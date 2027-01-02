"""Small, versioned projections over the shared evidence graph."""
from .capabilities import live


def apply_budget(c, b, event):
    if not b or not {"weeks", "weekly"} <= b.keys():
        return
    weeks, weekly = b["weeks"], b["weekly"]
    if not all(type(v) in (int, float) and v > 0 for v in (weeks, weekly)):
        return
    current = dict(weeks=weeks, weekly=weekly, available=round(weeks*weekly,2))
    if c.context.get("effective_budget") != current:
        c.context.update(effective_budget=current, budget_event=event)
    if "confirmed" in b:c.context["budget_confirmed"]=list(b["confirmed"])
    c.context.update(horizon=f"{weeks:g}周", weekly_hours=weekly)


def active_plan(c):
    for a in reversed(c.artifacts):
        p = a.get("learning", {})
        if a.get("branch") or not p.get("ledger") or p.get("comparison_only"):
            continue
        refs = [f["id"] for f in a.get("findings", []) if f.get("product") == "L03"
                and not f.get("quarantined") and live(c.graph, f["id"])]
        if not refs:
            continue
        r = p["routes"][p["pick"]]
        b = p["budget"]
        return dict(version=a["id"], refs=refs, route=r.get("original_name") or r["name"],
                    weeks=b["weeks"], weekly=b["weekly"], hours=r["cost"]["hours"],
                    shortfall=r["cost"]["shortfall"], scope=[t["name"] for t in p["shared"]+r["tasks"]],
                    unresolved=a.get("unresolved", [])[:3])
    return {}


def ranking(arts, valid):
    for a in reversed(arts):
        r = a.get("ranking")
        if r and not a.get("branch") and r["refs"] and set(r["refs"]) <= valid:
            return r
    return {}


def record_order(c, a, order, reason, visible, refs):
    if not isinstance(order, list) or len(order) < 2 or not refs or a.get("branch"):
        return
    if not all(isinstance(x, str) and x.strip() and len(x) <= 50 and x in visible for x in order):
        return
    if len(set(order)) != len(order) or not isinstance(reason, str) or not reason.strip():
        return
    old = ranking(c.artifacts[:-1], {k for k in c.graph.nodes if live(c.graph, k)})
    changed = bool(old and order != old["order"])
    a["ranking"] = dict(version=a["id"], order=order, reason=reason[:150],
                        previous=old.get("version"), changed=changed, refs=refs[:4])
    imp = a.get("impact")
    if old and imp and (changed or imp.get("kind") in ("strengthen","retain")):
        imp.update(before=" > ".join(old["order"]), after=" > ".join(order), why=reason[:150])
        if changed:
            imp["kind"] = "revise"
        elif imp["kind"] == "revise":
            imp["kind"] = "strengthen"
        if a.get("exchange_record", {}).get("impact"):
            a["exchange_record"]["impact"] = imp


RANKING = """在上述 JSON 同一对象中补齐 "order":[] 和 "order_reason":"" 两个字段。明确给出排序时 order 为从高到低的方向全名数组，与正文完全相同，order_reason 为依据或调位原因。没有排序则留空。历史名次仅以上次有效排序为准。名次变化须在正文指出新增证据或偏好，不能称为维持。用户选择、短期试做与职业适配度分开说。"""
