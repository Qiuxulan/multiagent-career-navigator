"""Small, role-specific model inputs. Keep the full ledger for local validation."""
import json


def size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def take(rows, budget):
    """Select whole records, never slice JSON or join parts of an evidence quote."""
    kept = []
    for row in rows:
        cost = size(row) + 1
        if cost <= budget:
            kept.append(row)
            budget -= cost
    return kept


def brief_task(task):
    return {k: task[k] for k in ("id", "role", "intent", "trigger", "status", "artifact_id",
                                  "basis_refs", "depends_on", "expected_output", "planning_context")
            if k in task}


def task_summary(task):
    return dict(brief_task(task), question=task["question"][:200], reason=task["reason"][:140])


def artifact_summaries(artifacts, budget=3000):
    rows = []
    for a in reversed(artifacts):
        row = {k: a[k] for k in ("id", "task_id", "role", "intent", "status") if k in a}
        for key in ("unresolved", "changes"):
            if a.get(key):
                row[key] = [str(v)[:110] for v in a[key][:2]]
        row["findings"] = [{"id": f.get("id"), "state": f.get("state"),
                            "statement": f["statement"][:95]}
                           for f in a.get("findings", []) if f.get("state") != "superseded"][:2]
        rows.append(row)
    return take(rows, budget)


def evidence(history, dispatch, budget):
    """Prefer the requested evidence, then mix recent findings across roles."""
    refs = set((dispatch or {}).get("basis_refs", []))
    state = history.get("协作状态", {})
    rows = []
    for order, a in enumerate(reversed(state.get("artifacts", []))):
        for i, f in enumerate(a.get("findings", [])):
            if f.get("state") == "superseded":
                continue
            ids = f.get("evidence_refs", [])
            match = f.get("id") in refs or bool(refs.intersection(ids))
            rank = 0 if match else 1 if a.get("id") in refs else 2
            row = dict(artifact=a.get("id"), role=a.get("role"), id=f.get("id"),
                       state=f.get("state"), evidence_refs=ids[:5], statement=f["statement"][:180])
            if f.get("quote"):
                row["quote"] = f["quote"][:130]
            if f.get("product"):
                row["product"] = f["product"]
            if f.get("provenance"):
                row["provenance"] = f["provenance"]
            rows.append(((rank, i + order, order), row))
        for p in a.get("sources", []):
            if p.get("id") in refs and p.get("text"):
                rows.append(((0, 0, order), dict(id=p["id"], kind=p.get("kind"),
                                                quote=p["text"][:190])))
    for i, t in enumerate(reversed(history.get("已有发言", []))):
        for c in t.get("personal", {}).get("claims", []):
            if c.get("status") in ("stale", "superseded") or c.get("id") not in refs:
                continue
            rows.append(((0, 0, i), dict(id=c["id"], state=c.get("status"),
                                         statement=str(c.get("fact", ""))[:150],
                                         quote=str(c.get("quote", ""))[:130])))
    rows.sort(key=lambda r: r[0])
    return take((r for _, r in rows), budget)


def learning_input(task, history, dispatch, *, reduced=False):
    from .dispatch_rules import SCENARIOS
    goal = history.get("用户目标", task)
    data = {"当前任务": task}
    if goal != task:
        data["用户目标"] = goal
    if dispatch:
        data["调度指令"] = brief_task(dispatch)
        data["允许的后续动作"] = {k: v[0] for k, v in SCENARIOS.items()}
        data["上游依据"] = evidence(history, dispatch, 2150 if dispatch.get("cooperative") else 2300 if reduced else 5700)
        data["待解决"] = take(({"task_id": a["task_id"], "id": a["id"],
                               "gap": str(a["unresolved"][0])[:110]}
                              for a in reversed(history.get("协作状态", {}).get("artifacts", []))
                              if a.get("unresolved") and a.get("task_id")), 520 if reduced else 1100)
    seen = set()
    recent = []
    for t in reversed(history.get("已有发言", [])):
        role = t.get("role")
        if role in seen or not t.get("answer"):
            continue
        seen.add(role)
        recent.append({"role": role, "summary": t["answer"][:120 if reduced else 330]})
    data["近期发言"] = recent
    return data


def workflow_ask(model, stage, system, data, smaller, *, incremental=None):
    if stage.startswith("path."):
        from .advisors import instructions
        system = instructions("学习规划") + system
    if hasattr(model, "ask_bounded"):
        if stage == "path.design" and data.get("调度指令", {}).get("intent") in ("draft_path", "new_plan", "compare_paths"):
            from .segments import plan_parts
            ident = data["调度指令"].get("id")
            saved = getattr(model, "_plan_checkpoint", None)
            if not isinstance(saved, dict) or saved.get("key") != (ident, data):
                saved = {"key":(ident, data)}
                if ident and hasattr(model, "__dict__"):
                    model._plan_checkpoint = saved
            return plan_parts(lambda prompt, full, short: model.ask_bounded(stage, prompt, full, short),
                              system, data, smaller, saved, incremental)
        return model.ask_bounded(stage, system, data, smaller)
    return model.ask(system, data)
