import argparse
import json
from pathlib import Path

from jnit.agents import ROLES
from jnit.model import Model
from jnit.scheduler import run
from jnit.site_search import site_settings


def main():
    parser = argparse.ArgumentParser(description="JNIT 最小单角色与多角色调用")
    parser.add_argument("question", help="本次任务或问题")
    parser.add_argument("--role", choices=ROLES, help="只调用一个角色")
    parser.add_argument("--first-role", choices=ROLES, default="个人分析")
    parser.add_argument("--max-turns", type=int, help="仅在需要限制实验步数时指定")
    parser.add_argument("--output", type=Path, help="保存本次运行的 JSON 记录")
    parser.add_argument("--job-sites", default="", help="职业匹配只查这些域名，逗号分隔")
    parser.add_argument("--industry-sites", default="", help="行业分析只查这些域名，逗号分隔")
    parser.add_argument("--learning-sites", default="", help="学习规划只查这些域名，逗号分隔")
    parser.add_argument("--materials", type=Path, help="授权读取的个人材料文件夹")
    parser.add_argument('--resource', action='append', default=[], help='添加文件、文件夹或公开网址，可重复使用')
    parser.add_argument('--name', default='', help='论文署名匹配用的完整姓名，多个别名用逗号分隔')
    parser.add_argument('--min-handoffs',type=int,default=0,help='群聊最低实际转交数')
    parser.add_argument("--strategy",choices=("dynamic","fixed"),default="dynamic",help="动态调度或固定轮询对照")
    args = parser.parse_args()
    if args.max_turns is not None and args.max_turns < 1:
        parser.error("最大轮数应为正整数")
    try:
        from jnit.personal.materials import resources_from_message, names_from_message
        resources=[{'location':value} for value in args.resource]+resources_from_message(args.question)
        model = Model()
        model.site_settings = site_settings({"职业匹配": args.job_sites, "行业分析": args.industry_sites,
                                             "学习规划": args.learning_sites})
        result = run(model, args.question, role=args.role,
                     first_role=args.first_role, max_turns=args.max_turns, materials=args.materials, resources=resources, names=args.name or names_from_message(args.question), min_handoffs=args.min_handoffs,policy="quality",strategy=args.strategy)
    except ValueError as error:
        parser.exit(1, str(error) + "\n")
    for turn in result["turns"]:
        print(f"\n第 {turn['turn']} 轮 · {turn['role']}\n{turn['answer']}")
        if turn["next_role"]:
            print(f"建议转交 {turn['next_role']}，处理 {turn['task']}\n原因：{turn['reason']}")
    print("\n运行状态：" + {"completed": "角色建议结束讨论", "single_completed": "单角色完成",
          "turn_limit": "达到轮数上限，尚未完成", "error": "执行失败", "insufficient_work":"有效工作不足，未达到协作目标", "needs_revision":"仍有未完成的核查或修订"}[result["status"]])
    if result.get("error"):
        print(result["error"])
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    return 1 if result["status"] in ("error", "turn_limit", "insufficient_work", "needs_revision") else 0


if __name__ == "__main__":
    raise SystemExit(main())
