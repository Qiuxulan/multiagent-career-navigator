import argparse
import json
from pathlib import Path

from jnit.agents import ROLES
from jnit.model import Model
from jnit.scheduler import run


def main():
    parser = argparse.ArgumentParser(description="JNIT 最小单角色与多角色调用")
    parser.add_argument("question", help="本次任务或问题")
    parser.add_argument("--role", choices=ROLES, help="只调用一个角色")
    parser.add_argument("--first-role", choices=ROLES, default="个人分析")
    parser.add_argument("--max-turns", type=int, default=8)
    parser.add_argument("--output", type=Path, help="保存本次运行的 JSON 记录")
    args = parser.parse_args()
    if args.max_turns < 1:
        parser.error("最大轮数应为正整数")
    try:
        result = run(Model(), args.question, role=args.role,
                     first_role=args.first_role, max_turns=args.max_turns)
    except ValueError as error:
        parser.exit(1, str(error) + "\n")
    for turn in result["turns"]:
        print(f"\n第 {turn['turn']} 轮 · {turn['role']}\n{turn['answer']}")
        if turn["next_role"]:
            print(f"建议转交 {turn['next_role']}，处理 {turn['task']}\n原因：{turn['reason']}")
    print("\n运行状态：" + {"completed": "角色建议结束讨论", "single_completed": "单角色完成",
          "turn_limit": "达到轮数上限，尚未完成", "error": "执行失败"}[result["status"]])
    if result.get("error"):
        print(result["error"])
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    return 1 if result["status"] in ("error", "turn_limit") else 0


if __name__ == "__main__":
    raise SystemExit(main())
