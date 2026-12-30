"""Build a version-local read model. Historical utterances stay immutable."""

from collections import Counter
from copy import deepcopy
import re


def cut_line(data):
    budget = data.get("budget")
    if not budget or not data.get("schedule"):
        return None
    available = Counter()
    later = Counter()
    for week in data["schedule"]:
        bucket = available if week["week"] <= budget["weeks"] else later
        for part in week["parts"]:
            bucket[part["id"]] += part["minutes"]
    groups = {"finish": [], "progress": [], "defer": []}
    for task in data["tasks"]:
        key = task["id"]
        done, extra = available[key], later[key]
        if not (done or extra):
            continue
        kind = "progress" if done and extra else "finish" if done else "defer"
        groups[kind].append(dict(id=key, name=task["name"], inside=done, later=extra))
    return groups


def time_fact(f):
    return f.get("product") == "L03" or bool(
        re.search(
            r"\d+(?:\.\d+)?\s*(?:小时|周|h\b|h可用)", f.get("statement", ""), re.I
        )
        and re.search(
            r"预算|试算|可用|投入|装不下|超出|准备时间|缺口|计划|小时.{0,15}小时",
            f["statement"],
        )
    )


def project(job):
    report = job.get("report")
    if not report or job.get("mode") != "group":
        return
    ledger = job.get("coordination", {}).get("artifacts", [])
    if not ledger:
        return
    updates = job.get("feedback", [])
    report["feedback"] = deepcopy(updates)
    times = [
        event
        for event in report["feedback"]
        if "time" in event.get("intents",[event["kind"]]) and event.get("actions") and not event.get("same_budget")
    ]
    history = {}
    report["archive"] = []
    for a in ledger:
        match = re.fullmatch(r"A(\d+)", a.get("id", ""))
        if not match:
            continue
        n = int(match[1])
        for f in a.get("findings", []):
            fid = f["id"]
            old = f.get("state") == "superseded"
            replacement = f.get("replaced_by", "")
            from .cooperation import time_dependent
            dependent=time_dependent(a,f) if job.get("coordination",{}).get("engine") else (time_fact(f) and a["role"] != "个人分析")
            if dependent:
                next_ev = next((e for e in times if e["actions"][0]["turn"] > n), None)
                if next_ev:
                    old = True
                    replacement = next_ev["id"]
                    if fid not in next_ev["retired"]:
                        next_ev["retired"].append(fid)
            history[fid] = dict(
                id=fid,
                claim=f["statement"],
                refs=f.get("evidence_refs", []),
                turn=n,
                grade="已替代" if old else "历史依据",
                replaced_by=replacement,
            )
    retired = {k for k, v in history.items() if v["grade"] == "已替代"}
    visible = set()
    current_time = times[-1] if times else None
    for section in report["sections"]:
        section["findings"] = [f for f in section["findings"] if f["id"] not in retired]
        for f in section["findings"]:
            visible.add(f["id"])
            if (
                current_time
                and section["agent"] == "learning"
                and f["topic"] == "投入比较"
            ):
                f["refs"] = list(dict.fromkeys([current_time["id"]] + f["refs"]))
        if section["agent"] != "learning":
            for k, ids in section["data"].items():
                if isinstance(ids, list):
                    section["data"][k] = [i for i in ids if i not in retired]
        else:
            report["capacity"] = cut_line(section["data"])
            cap = report["capacity"]
            if cap and (cap["progress"] or cap["defer"]):
                names = lambda group: "、".join(i["name"] for i in cap[group]) or "无"
                note = f"按排期预计可完成「{names('finish')}」，只能部分完成「{names('progress')}」，暂缓「{names('defer')}」。以逐项验收为准。"
                if note not in section["limitations"]:
                    section["limitations"].insert(0, note)
        if current_time:
            section["limitations"] = [
                v.replace("与每周可投入时间", "") for v in section["limitations"]
            ]
            if len(times) > 1:
                # Keep changes as a history, with the earlier window clearly labelled.
                n = current_time.get("new_budget", {}).get("weeks")

                def annotate(value):
                    w = re.search(r"(\d+)\s*周内", value)
                    return (
                        "旧版记录 · " + value
                        if w
                        and n
                        and int(w[1]) != n
                        and not value.startswith("旧版记录")
                        else value
                    )

                section["changes"] = [annotate(v) for v in section.get("changes", [])]
    report["archive"] = [entry for k, entry in history.items() if k not in visible]
    report["evidence_index"] = {
        a["id"]: [f["id"] for f in a.get("findings", [])] for a in ledger
    }
    report["feedback_by_id"] = {
        u["id"]: {"source": u["source"], "status": u["status"], "text": u["text"]}
        for u in updates
    }
    # Do not silently lose terminal ids when the report is exported separately.
    report["terminal_refs"] = {
        c["id"]: c.get("provenance", "本机材料")
        for c in (job.get("personal") or {}).get("claims", [])
    }
    for a in ledger:
        for s in a.get("sources", []):
            if s.get("id"):
                report["terminal_refs"][s["id"]] = s.get("title", "公开材料")
    report["terminal_refs"]["USER_GOAL"] = "用户目标"
