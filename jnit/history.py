"""Public, request-scoped playback. Never import these snapshots into a model prompt."""
import re


def segment(job):
    fields = ("id", "goal", "created", "revision", "status", "parent_id", "scoped", "mention")
    result = {key: job.get(key) for key in fields}
    result["feedback"] = [
        {key: event[key] for key in ("id", "text", "target", "source", "kind", "status",
                                   "adopted_by", "routing", "impact") if key in event}
        for event in job.get("feedback", [])
        if event.get("source") in ("群聊", "报告追问")
    ]
    result["questions"] = [q for q in job.get("questions", []) if q.get("status") == "shared"]
    result["turns"] = []
    for turn in job.get("turns", []):
        view = {k: turn[k] for k in ("role", "turn", "speaker", "chat_text", "answer",
                "discussion_turn", "receipt_only", "message", "metrics", "selection",
                "dispatch", "initial_next_dispatch", "input_task", "next_role", "reason") if k in turn}
        if turn.get("personal"):
            view["personal"] = {k:v for k,v in turn["personal"].items()
                                if k in ("trace","claims","sources","papers","gaps")}
        view["artifact"] = {k: v for k, v in (turn.get("artifact") or {}).items() if k in
            ("independent", "council", "forum", "speaker_text", "event", "search_trace", "findings", "peer_review", "brief")}
        result["turns"].append(view)
    report = job.get("report") or {}
    result["has_report"] = bool(report.get("sections"))
    result["sources"] = report.get("edition", {}).get("sources", [])
    return result


def ancestors(job, load):
    """Branch-local ancestry. A missing/corrupt link cannot expose another room."""
    seen = {job["id"]}
    history = []
    while job.get("parent_id"):
        parent = job["parent_id"]
        if not isinstance(parent, str) or not re.fullmatch("[0-9a-f]{32}", parent) or parent in seen:
            return history[::-1], True
        seen.add(parent)
        old = load(parent)
        if not old or old.get("id") != parent or job.get("solo") != old.get("solo"):
            return history[::-1], True
        history.append(segment(old))
        job = old
    return history[::-1], False
