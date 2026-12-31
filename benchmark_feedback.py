"""Run a new, paid trial against a local server using a previously saved public case."""

import argparse, json, time
from pathlib import Path
import requests

p = argparse.ArgumentParser()
p.add_argument("original", type=Path)
p.add_argument("--port", type=int, default=8011)
p.add_argument("--label", default="trial")
args = p.parse_args()
c = requests.Session()
c.trust_env = False
base = "http://127.0.0.1:%s/api/runs" % args.port


def req(path="", **kw):
    r = (
        c.post(base + path, json=kw, timeout=30)
        if kw
        else c.get(base + path, timeout=30)
    )
    if not r.ok:
        raise ValueError((r.status_code, r.text[:250]))
    return r.json()


src = json.loads(args.original.read_text("utf8"))
out = args.original.parent / args.label
out.mkdir(exist_ok=False)


def save(name, obj):
    (out / name).write_text(json.dumps(obj, ensure_ascii=False), "utf8")


def new(text, prev=None):
    r = req(
        goal=text,
        parent_id=prev,
        resources=[
            {k: s[k] for k in ("location", "category")} for s in src["resources"]
        ],
        start_analysis=True,
        site_settings=src["site_settings"],
        max_turns=26,
        names=src.get("names", ""),
    )
    return r["id"]


def msg(kind, **kw):
    return req("/" + jid + "/messages", type=kind, **kw)


def fetch():
    return req("/" + jid)


def md(j):
    return [
        (t["turn"], t["role"], t["artifact"]["intent"], t["artifact"]["status"])
        for t in j["turns"]
    ]


checks = {}
jid = new(src["goal"])
print("start", jid, flush=True)
save("ids.json", [jid])
n = -1
asked = shared = False
clock = time.monotonic()
while time.monotonic() - clock < 1500:
    j = fetch()
    if len(j["turns"]) != n:
        n = len(j["turns"])
        print("progress", n, md(j)[-1:], j["status"], flush=True)
    if j["status"] != "running":
        break
    if n >= 2 and not asked:
        msg(
            "public",
            target="职业匹配",
            text="你刚才引用的硕士研究型岗位会不会把本科实习的门槛估高了？请只按已经找到的原文解释，明确保留或撤回什么。",
        )
        asked = True
    if not shared and any(t["artifact"]["intent"] == "draft_path" for t in j["turns"]):
        msg("pause")
        try:
            time.sleep(0.4)
            before = fetch()
            item = msg(
                "private",
                target="学习规划",
                text="我有个叫青桐蓝雨的私人安排，未来6周每周只能投入5小时。请帮我先在这里试算一下。",
            )
            for _ in range(20):
                entry = req("/" + jid + "/inbox")["threads"]["学习规划"][-1]
                if entry["state"] != "生成中":
                    break
                time.sleep(0.25)
            assert entry["summary"] == "6周，每周5小时", entry["summary"]
            after = fetch()
            checks.update(
                paused=after["paused"],
                private_reply=entry["state"],
                private_summary=entry["summary"],
                before_public=len(before["shared_updates"]),
                after_private=len(after["shared_updates"]),
                private_hidden="青桐蓝雨" not in json.dumps(after, ensure_ascii=False),
                paused_round=len(after["turns"]),
            )
            msg("share", target="学习规划", id=item["ids"][0], text=entry["summary"])
            checks["after_share"] = len(fetch()["shared_updates"])
            save("checks.json", checks)
            shared = True
            print("shared", checks, flush=True)
        finally:
            msg("resume")
    time.sleep(0.5)
save("first.json", j)
print(
    j["status"],
    j.get("metrics"),
    str(j.get("coordination", {}).get("completion_gaps"))[:350],
    flush=True,
)
if j["status"] == "completed" and shared:
    first = jid
    jid = new(
        "我调整一下准备时间，现在有8周，每周可以学习10小时。请沿用之前的岗位和行业资料，重排学习任务并复核职业方向。",
        first,
    )
    save("ids.json", [first, jid])
    print("follow", jid, flush=True)
    for _ in range(1000):
        j = fetch()
        if j["status"] != "running":
            break
        time.sleep(0.6)
    save("second.json", j)
    print(j["status"], j.get("metrics"), md(j), flush=True)
