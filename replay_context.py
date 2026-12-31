"""Measure the old & new request bodies on an exported failed group run. No model calls."""
import argparse
from copy import deepcopy
import json
import sys

from jnit.context_budget import learning_input, size
from jnit.coordinator import Coordinator
from jnit.dispatch_rules import scenario_catalog
from jnit.scheduler import discussion_view


def measure(record):
    co = record["coordination"]
    turns = record["turns"]
    task = next(t for t in co["tasks"] if t["role"]=="学习规划" and t["status"]=="failed")
    task = dict(task, status="running")
    state = dict(user_goal=record["goal"], tasks=deepcopy(co["tasks"]),
                 artifacts=co["artifacts"], planning_context={})
    for a in co["artifacts"]:
        state["planning_context"].update(a.get("planning_context") or {})
    for row in state["tasks"]:
        if row["id"] == task["id"]:
            row.update(task)
    dispatch = dict(task, user_goal=record["goal"], planning_context=state["planning_context"])
    history = {"用户目标": record["goal"],
               "已有发言": discussion_view(record.get("context", []) + turns),
               "调度指令": dispatch, "协作状态": state}
    old = {"当前任务": task["question"], "讨论记录": history, "调度指令": dispatch,
           "允许的后续动作": scenario_catalog()}
    new = learning_input(task["question"], history, dispatch)
    reduced = learning_input(task["question"], history, dispatch, reduced=True)
    refs = set(task["basis_refs"]) - {"USER_GOAL"}
    def retained(payload):
        items = payload.get("上游依据", [])
        used = {i.get("id") for i in items} | {i.get("artifact") for i in items}
        for item in items:
            used.update(item.get("evidence_refs", []))
        return len(refs & used)
    ready = Coordinator(record["goal"])
    ready.artifacts=co["artifacts"]
    ready.tasks={t["id"]:t for t in state["tasks"]}
    ready.record_failure(ready.tasks[task["id"]], RuntimeError("模拟失败"))
    class Local:
        def ask(self, *args):
            return {"index":0}
    following=ready.choose(Local())
    print(json.dumps(dict(completed_turns=len(turns), original_body_chars=size(old),
                          new_body_chars=size(new), retry_body_chars=size(reduced),
                          required_refs=len(refs), retained=retained(new), retry_retained=retained(reduced),
                          next_independent_role=following["role"] if following else None),
                     ensure_ascii=False))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", help="导出的群聊 JSON 文件。使用 - 从标准输入读取")
    args=parser.parse_args()
    if args.record == "-":
        measure(json.load(sys.stdin))
    else:
        with open(args.record,encoding="utf-8-sig") as source:
            measure(json.load(source))
