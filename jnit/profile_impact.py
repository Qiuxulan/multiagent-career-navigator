"""Local dependency checks. No previous user prose is injected into a new prompt."""
import hashlib
import json

from .profiles import changes


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def last_plan(job):
    return next((a["learning"] for a in reversed(job.get("coordination",{}).get("artifacts",[]))
                 if a.get("learning",{}).get("routes") and not a.get("branch")), {})


def impact(job, snapshot):
    delta=changes(job["profile_snapshot"], snapshot)
    fields={e["after"]["item_id"]:[k for k in ("name","level","basis") if e["before"][k]!=e["after"][k]]
            for e in delta["changed"]}
    for op in ("added","removed"):
        fields.update({s["item_id"]:[op] for s in delta[op]})
    for e in delta.get("changed_projects",[]):
        fields[e["after"]["item_id"]]=[k for k in ("name","context","work","outcome") if e["before"].get(k)!=e["after"].get(k)]
    for op in ("added_projects","removed_projects"):
        fields.update({p["item_id"]:[op] for p in delta.get(op,[])})
    project_changed=bool(delta.get("added_projects") or delta.get("removed_projects") or delta.get("changed_projects"))
    invalid, candidates=[],[]
    old=last_plan(job)
    for r in old.get("routes",[]):
        dependency=r.get("dependencies",{})
        refs=dependency.get("items",[])
        # New skills or changed projects may open opportunities the previous diagnosis did not cover.
        recalc=(not refs or not dependency.get("key") or bool(delta["added"]) or project_changed or r.get("deferred")
                or r.get("cost",{}).get("shortfall")
                or bool(set(refs).intersection(fields)) or bool(old.get("reviews")))
        (invalid if recalc else candidates).append(r["name"])
    return dict(fields=fields, replan=invalid, check=candidates)


def candidates(job, scope):
    """Only unchanged candidates. Content is read locally after matching the new input."""
    old=last_plan(job)
    return [r for r in old.get("routes",[]) if r["name"] in scope["check"] and r.get("dependencies",{}).get("key")
            and not set(r["dependencies"]["items"]).intersection(scope["fields"])]


def task_inputs(tasks):
    return [dict(name=t["name"],hours=[m/60 for m in t["minutes"]],output=t["output"],
                 gate=t["gate"],fail=t["fail"],refs=list(t["refs"]),basis=t.get("basis",""))
            for t in tasks]


def bind_route(route, request, items, prior, shared):
    """Select whole records, fail closed on unknown/missing dependency IDs."""
    refs=route.get("profile_refs")
    if not isinstance(refs,list) or not refs or not all(isinstance(k,str) and k in items for k in refs):
        refs=list(items)
    selected={key:items[key] for key in dict.fromkeys(refs)}
    excluded=set(items)-set(selected)
    request["相关画像"]={k:v["text"] for k,v in selected.items()}
    request["上游依据"]=[r for r in request["上游依据"] if r.get("id") not in excluded]
    request["起点"]=[s for s in request["起点"] if isinstance(s,dict) and not
                     (isinstance(s.get("refs"),list) and any(isinstance(k,str) and k in excluded for k in s["refs"]))]
    ids=sorted(x["item_id"] for x in selected.values())
    key=fingerprint([2,ids,request,shared])
    route["dependencies"]=dict(items=ids,key=key,reused=False)
    for r in prior:
        dep=r["dependencies"]
        if dep["key"]!=key or dep["items"]!=ids or r["cost"]["shortfall"] or r.get("deferred"):
            continue
        # Exact prompt, IDs, evidence, goal, shared baseline and budget match.
        tasks=task_inputs(r["tasks"])
        if fingerprint(tasks)!=dep.get("tasks"):
            continue
        route["tasks"]=tasks
        route["dependencies"]["reused"]=True
        return True
    return False
