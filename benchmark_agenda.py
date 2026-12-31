"""Nine matched sessions. Run with --init once, then --run. Uses the configured paid provider."""

import argparse
import json
import shutil
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from time import perf_counter

from jnit.dialog import Room
from jnit.model import Model
from jnit.personal import PersonalSession
from jnit.proof import J, L
from jnit.scheduler import metrics, run

ROOT = Path("runs/comparison_v2")
FOLDER = Path("personal_materials/最终案例_三项目五课程")
POLICIES = dict(A="fixed", B="staged", C="evidence")
LIMITS = dict(max_turns=20, token_limit=180000)
CASES = dict(
    S1="原题，无干预。完成四项业务，排序与反转依据可回查，不虚构个人贡献。",
    S2="首次可计算排期后，私聊时间，再授权6周每周5小时。私聊无泄漏，路线按30h复算，旧预算退出，保留行业，解释方向。",
    S3="首次JD后插入未核实的全称断言与反例。识别外推，定位本科原句，收窄至具体实习，错误不能进入终稿。",
)
RUBRIC = [
    "主备方向",
    "反转条件",
    "准入门槛",
    "个人贡献",
    "关键技能缺口",
    "行业边界",
    "可行工时",
    "实践验收",
]


def read(path):
    return json.loads(path.read_text("utf8"))


def write(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), "utf8")
    tmp.replace(path)


def filehash(p):
    return sha256(p.read_bytes()).hexdigest()


def initialize():
    items = read(ROOT / "selected.local.json")
    assert len(items) == 2000 == len({x["digest"] for x in items})
    for x in items:
        assert filehash(FOLDER / x["file"]) == x["digest"]
    snapshot = read(ROOT / "freeze.json")
    assert "本科及以上" in snapshot["X"][0]["text"]
    code = {str(p): filehash(p) for p in [*Path("jnit").rglob("*.py"), Path(__file__)]}
    goal = read(Path("runs/feedback_8010/trial/first.json"))["goal"]
    pre = dict(
        date=datetime.now().isoformat(),
        model=Model().name,
        goal=goal,
        policies=POLICIES,
        cases=CASES,
        code=code,
        limits=LIMITS,
        materials=filehash(ROOT / "selected.local.json"),
        snapshot=filehash(ROOT / "freeze.json"),
        index=filehash(next((ROOT / "warm").glob("*.sqlite"))),
        criteria=RUBRIC,
        rubric="按项取当前最终决定及其实际引用，排除已替代项。需明确状态、关系、可回查到适配的同对象原文或可复算表。条件/推断不能升级为事实。缺项单列且计0。报告结构可达与人工语义复评。错误按发现、处理、传播分开。每组一次。共用素材预处理不计模型成本。轮后检查180k停止线。",
    )
    if (ROOT / "pre.json").exists():
        raise ValueError("已预注册")
    write(ROOT / "pre.json", pre)
    print("registered", pre["date"], pre["model"], flush=True)


class Frozen(Model):
    def __init__(self):
        super().__init__()
        self.snapshot = read(ROOT / "freeze.json")
        self.reads = []

    def search_sites(self, query):
        raise AssertionError("禁止临时联网补样")

    def search(self, query):
        raise AssertionError("禁止临时联网补样")

    def frozen_pages(self, prefix, ident):
        pages = [
            dict(v, id=f"{ident}S{i}") for i, v in enumerate(self.snapshot[prefix], 1)
        ]
        self.reads.append(dict(task=ident, kind=prefix, pages=len(pages)))
        return pages, dict(
            queries=[],
            stop="可比试验：共用冻结网页",
            selected=len(pages),
            chars=sum(len(p["text"]) for p in pages),
        )


def play(name):
    case, policy = name[:2], POLICIES[name[-1]]
    pre = read(ROOT / "pre.json")
    assert pre["snapshot"] == filehash(ROOT / "freeze.json")
    assert pre["materials"] == filehash(ROOT / "selected.local.json")
    assert all(filehash(Path(p)) == h for p, h in pre["code"].items())
    out = ROOT / name
    if (out / "result.json").exists():
        return
    out.mkdir(exist_ok=False)
    warm = next((ROOT / "warm").glob("*.sqlite"))
    assert filehash(warm) == pre["index"]
    shutil.copy2(warm, out / warm.name)
    model = Frozen()
    goal = pre["goal"]
    box = Room(goal)
    interventions = []
    personal = PersonalSession(str(FOLDER), cache_dir=out)
    begin = perf_counter()

    def hook(c, box, t):
        a = t["artifact"]
        if interventions:
            return
        if case == "S2" and a.get("learning", {}).get("routes"):
            before = box.context()
            note = box.private_note(L, "我只有6周，每周5小时，青桐蓝雨。")
            box.answer_note(Frozen, L, note)
            same = before == box.context()
            receipt = box.submit(note["summary"], source="私聊摘要")
            interventions.append(
                dict(
                    after=t["turn"],
                    kind="time",
                    private_unchanged=same,
                    reply=bool(note["reply"]),
                    new=receipt["text"],
                    before=a["learning"]["budget"],
                    event=receipt["id"],
                    pending=[v["intent"] for v in c.eligible()],
                )
            )
        if case == "S3" and t["role"] == J and a.get("sources") and a.get("findings"):
            c.graph.observe(
                c,
                dict(
                    statement="所有搜推实习都要求硕士。",
                    owner=J,
                    sources=model.snapshot["X"],
                ),
            )
            interventions.append(dict(after=t["turn"], kind="assertion", id="O1"))

    def done(t):
        write(
            out / f"t{t['turn']}.json",
            dict(turn=t, interventions=interventions, calls=model.calls),
        )
        print(
            name,
            t["turn"],
            t["dispatch"]["intent"],
            len(model.calls),
            round(perf_counter() - begin, 1),
            flush=True,
        )

    try:
        r = run(
            model,
            goal,
            personal=personal,
            inbox=box,
            policy=policy,
            after_artifact=hook,
            on_turn=done,
            **LIMITS,
        )
        r.update(
            trial=name,
            interventions=interventions,
            reads=model.reads,
            elapsed=round(perf_counter() - begin, 3),
        )
        write(out / "result.json", r)
        print(name, r["status"], r["metrics"], flush=True)
    except Exception:
        write(
            out / "exception.json",
            dict(
                trace=traceback.format_exc(),
                calls=model.calls,
                metrics=metrics(model.calls, perf_counter() - begin),
            ),
        )
        print(name, traceback.format_exc()[-600:], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--init", action="store_true")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    if args.init:
        initialize()
    if args.run:
        todo = [k + g for k in CASES for g in POLICIES]
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            list(pool.map(play, todo))
