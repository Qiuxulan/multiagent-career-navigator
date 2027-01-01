"""Compare live strategies on public teaching examples with equal budgets."""
if __package__:
    from ._bootstrap import ROOT
else:
    from _bootstrap import ROOT
import argparse
import csv
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from jnit.dialog import Room
from jnit.model import Model
from jnit.scheduler import run

CASES = {
    "retail": "我会基础 SQL，做过订单去重与汇总。请结合所附项目，比较数据分析和数据工程两个长期发展方向，核查真实岗位和业务需求，给出主备方向、能力差距、24周每周8小时的阶段路径及改选条件。",
    "booking": "我做过 Python 和 SQLite 预约服务。请比较后端开发和测试开发的长期发展，核查真实岗位与行业应用，制定24周每周8小时的项目、学习与复盘计划。",
    "search": "我参与过检索评测，向量索引由同学维护。请比较搜索推荐和智能体应用开发的长期发展，核查岗位和业务依据，给出24周每周8小时的成长路径，区分团队成果与个人能力。",
}
FIELDS = ("case", "repeat", "strategy", "status", "turns", "handoffs", "seconds",
          "input_tokens", "output_tokens", "searches", "failed_attempts", "truncated",
          "judgments", "cited_judgments", "open_issues", "gaps", "published", "event")


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), "utf8")


def summarize(case, repeat, strategy, result, event):
    co = result.get("coordination", {})
    metrics = result.get("metrics", {})
    nodes = co.get("evidence", {}).get("nodes", {})
    valid = [n for n in nodes.values() if n.get("kind") == "judgment"
             and n.get("state") in ("supported", "assumed") and not n.get("held")]
    return dict(case=case, repeat=repeat, strategy=strategy, status=result["status"],
                turns=len(result.get("turns", [])), handoffs=co.get("completed_handoffs", 0),
                seconds=metrics.get("seconds", 0), input_tokens=metrics.get("input", 0),
                output_tokens=metrics.get("output", 0), searches=metrics.get("searches", 0),
                failed_attempts=sum(not a["ok"] for a in result.get("attempts", [])),
                truncated=metrics.get("truncated", 0), judgments=len(valid),
                cited_judgments=sum(bool(n.get("leaves")) for n in valid),
                open_issues=sum(q["status"] == "open" for q in co.get("evidence", {}).get("issues", [])),
                gaps=len(co.get("completion_gaps", [])),
                published=bool(result.get("report", {}).get("decision_state", {}).get("published")),
                event=event)


def one(case, repeat, strategy, args, folder):
    model = Model()
    room = Room(CASES[case])
    room.pace = "auto"
    event = ""

    def milestone(coordinator, box, turn):
        nonlocal event
        if event:
            return
        if case == "booking" and turn["artifact"].get("learning"):
            box.submit("正式调整，仍是24周，每周只能投入5小时，请修改阶段规划。", source="实验条件变更")
            event = "约束变更"
        if case == "search" and turn["role"] == "职业匹配":
            coordinator.graph.observe(coordinator, dict(
                owner="职业匹配", statement="所有相关岗位都必须熟练使用某个框架，否则无法投递。",
                sources=[dict(title="实验注入的错误判断及对照原文（虚构）",
                              text="要求具备 Python 基础，熟悉相关开发框架者优先。")]))
            event = "错误注入"

    result = run(model, CASES[case], resources=[dict(location=str(ROOT/"examples"/case), category="project")],
                 inbox=room, policy="quality", strategy=strategy, max_turns=args.max_turns,
                 min_handoffs=0, token_limit=args.token_limit, after_artifact=milestone)
    row = summarize(case, repeat, strategy, result, event)
    write_json(folder/f"{case}-{repeat}-{strategy}.json", result)
    return row


def reports(folder, rows):
    with (folder/"summary.csv").open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    text = ["# 动态调度与固定轮询对照", "",
            "输入来自仓库虚构案例。两组使用相同模型、推理设置、工具、执行上限和反馈理解能力，仅改变候选任务排序。"
            "每次重新建立会话，每次重复交替两组顺序。实时搜索结果和模型随机性仍可能变化。", "",
            "retail 为普通任务，booking 在首份计划后注入时间变更，search 在首份岗位结果后注入虚构错误。"
            "event 为空表示没有到达触发点，不能计为完成对应场景。", "",
            "| " + " | ".join(FIELDS) + " |", "|" + "---|"*len(FIELDS)]
    text += ["| " + " | ".join(str(row[k]) for k in FIELDS) + " |" for row in rows]
    text += ["", "turns 为成功提交的后台步骤，包含总结，handoffs 为不同顾问间的转交。"
             "cited_judgments 仅统计有证据路径的判断，不代表语义正确率。published 也不代替人工质量评价。"
             "Token 包含接口返回的推理用量，searches 为调用次数，搜索费用不作估算。", "",
             "人工复核应核对主备方向是否回应目标、来源是否支持结论、变更是否落实、错误是否修正。"
             "原始 JSON 保留派单、证据、失败和调用记录。检索失败和未完成任务按原状态保留。"]
    (folder/"summary.md").write_text("\n".join(text)+"\n", "utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="执行真实模型和联网搜索，会产生费用；省略时仅生成实验清单")
    parser.add_argument("--case", choices=list(CASES), action="append")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--max-turns", type=int, default=20)
    parser.add_argument("--token-limit", type=int, default=180000)
    parser.add_argument("--output", type=Path, default=ROOT/"runs"/("comparison-"+datetime.now().strftime("%Y%m%d-%H%M%S")))
    args = parser.parse_args()
    if args.repeats < 1 or args.max_turns < 1 or args.token_limit < 1:
        parser.error("重复次数与预算必须为正整数")
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    cases = args.case or list(CASES)
    files = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
             for case in cases for p in sorted((ROOT/"examples"/case).rglob("*")) if p.is_file()}
    revision = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    write_json(folder/"manifest.json", dict(created=datetime.now(timezone.utc).isoformat(), revision=revision,
               dirty=bool(subprocess.check_output(["git","-C",str(ROOT),"status","--porcelain"])),
               cases={k:CASES[k] for k in cases}, files=files, repeats=args.repeats,
               max_turns=args.max_turns, token_limit=args.token_limit, executed=args.run))
    if not args.run:
        print("实验清单已生成。执行模型对照请加 --run。", folder)
        return 0
    model = Model()
    write_json(folder/"model.json", dict(name=model.name, reasoning_effort=model.reasoning_effort,
                                        intent_router=model.intent_router))
    rows = []
    for repeat in range(1, args.repeats+1):
        for case in cases:
            for strategy in (("dynamic","fixed") if repeat % 2 else ("fixed","dynamic")):
                print(case, repeat, strategy, flush=True)
                try:
                    row = one(case, repeat, strategy, args, folder)
                except (RuntimeError, ValueError, OSError, KeyError, TypeError) as error:
                    row = dict.fromkeys(FIELDS, 0)
                    row.update(case=case, repeat=repeat, strategy=strategy, status="error", event="")
                    write_json(folder/f"{case}-{repeat}-{strategy}-error.json", dict(error=type(error).__name__))
                rows.append(row)
                reports(folder, rows)
    print(folder/"summary.md")
    return int(any(r["status"] != "completed" for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
