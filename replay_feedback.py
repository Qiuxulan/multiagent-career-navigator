"""Real API integration test. Uses only the user's approved summaries, not private transcripts."""

from pathlib import Path
import os
import json, sys, time
from copy import deepcopy
import server
from jnit.dialog import Room
import json, re
from pathlib import Path
from collections import Counter

rid = os.environ["JNIT_REPLAY_ROOM"]
path = Path("runs/rooms") / (rid + ".json")
r = json.loads(path.read_text("utf-8"))
c = r.get("coordination", {})
ev = c.get("evidence", {})
g = ev.get("nodes", {})
ts = r["turns"]
arts = c.get("artifacts", [])
report = r.get("report", {})
issues = ev.get("issues", [])


def keys(d):
    return list(d.keys()) if isinstance(d, dict) else type(d)


rooms = [r]
while rooms[0].get("parent_id"):
    rooms.insert(
        0,
        json.loads((path.parent / (rooms[0]["parent_id"] + ".json")).read_text("utf8")),
    )


def bind(i):
    global r, c, ev, g, ts, arts, report, issues
    r = rooms[i - 1]
    c = r["coordination"]
    ev = c["evidence"]
    g = ev["nodes"]
    ts = r["turns"]
    arts = c["artifacts"]
    report = r["report"]
    issues = ev["issues"]


def head(i):
    bind(i)
    print(
        "V",
        i,
        r["goal"],
        r["created"],
        r["scoped"],
        r["status"],
        len(ts),
        c["completed_handoffs"],
        c["stop_reason"],
        r["metrics"],
        len(r["calls"]),
        len(r["context"]),
    )


base = Path("runs/feedback_review") / sys.argv[1]
assert base.resolve().parent == Path("runs/feedback_review").resolve()
base.mkdir(parents=True, exist_ok=True)
orig = server.run


class ReplayRoom(Room):
    last = None

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        ReplayRoom.last = self


server.Room = ReplayRoom
app = server.create_app(archive_dir=base / "rooms")
client = app.test_client()


def emit(*args):
    print(*args, flush=True)


def save(name, obj):
    (base / name).write_text(json.dumps(obj, ensure_ascii=False), "utf-8")


def execute(*args, **kw):
    box = kw["inbox"]

    def hook(c, b, t):
        if v==1 and t["turn"] in (4,8):
            idx=0 if t["turn"]==4 else 1
            e=rooms[0]["feedback"][idx]
            note=b.private_note(e["owner"],e["text"])
            note.update(summary=e["text"],state="已回复")
            note["shared"]=b.submit(e["text"],source="私聊摘要")["id"]
            if idx:b.respond("constraints","",False,True) if b.items.get("constraints",{}).get("status")=="open" else None
        emit(
            v,
            t["turn"],
            t["role"],
            t["dispatch"]["intent"],
            t["artifact"].get("decision_gaps", ""),
            t["artifact"].get("ownership_blocks", ""),
        )

    result = orig(*args, after_artifact=hook, **kw)
    return result


server.run = execute
parent = None
first_new = 1
for v, original in enumerate(rooms, 1):
    dest = base / f"v{v}.json"
    if dest.exists():
        old = json.loads(dest.read_text("utf8"))
        parent = old["id"]
        first_new = old["turns"][-1]["turn"] + 1
        continue
    if v > 1 and len(sys.argv) > 2 and v > int(sys.argv[2]):
        break
    form = dict(
        goal=original["goal"],
        max_turns=20,
        start_analysis=True,
        parent_id=parent,
        resources=original["resources"],
        site_settings=original["site_settings"],
        names=original.get("names", ""),
        policy="quality",
        mention="个人分析" if v == 4 else "",
    )
    if v in (2, 3):
        # Reconstruct the already-authorized note link in the parent room using the public receipt.
        who = "个人分析"
        boxbox = ReplayRoom.last
        entry = boxbox.private_note(who, original["goal"])
        entry.update(summary=original["goal"], state="已回复")
        form.update(share_origin={"role": who, "id": entry["id"]})
    res = client.post("/api/runs", json=form)
    assert res.status_code == 202, res.get_json()
    job = res.get_json()["id"]
    final = base / "rooms" / (job + ".json")
    for _ in range(1800):
        if final.exists():
            break
        time.sleep(0.5)
    assert final.exists()
    old = json.loads(final.read_text("utf8"))
    emit(
        "END",
        v,
        old["status"],
        old.get("metrics"),
        old.get("coordination", {}).get("completion_gaps"),
        old.get("scoped"),
    )
    if old["status"] == "error" or not old["turns"]:
        break
    save(dest.name, old)
    parent = job
    first_new = old["turns"][-1]["turn"] + 1
