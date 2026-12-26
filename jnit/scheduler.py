from dataclasses import asdict

from .agents import ROLES, invoke


def run(model, goal, *, role=None, first_role="个人分析", max_turns=8):
    """Execute one role or follow explicit handoffs until completion or the cap."""
    if max_turns < 1:
        raise ValueError("最大轮数应为正整数")
    current = role or first_role
    if current not in ROLES:
        raise ValueError("未知角色：" + current)
    result = {"goal": goal, "mode": "single" if role else "group", "turns": [],
              "status": "running"}
    task = goal
    for number in range(1, (1 if role else max_turns) + 1):
        try:
            reply = invoke(model, current, task,
                           {"用户目标": goal, "已有发言": result["turns"]})
        except (ValueError, RuntimeError, KeyError, TypeError, IndexError) as error:
            result.update(status="error", error=str(error), failed_role=current)
            break
        result["turns"].append({"turn": number, "role": current, "input_task": task,
                                **asdict(reply)})
        if role:
            result["status"] = "single_completed"
            break
        if not reply.next_role:
            result["status"] = "completed"
            break
        current, task = reply.next_role, reply.task
    if result["status"] == "running":
        result["status"] = "turn_limit"
    result["calls"] = list(getattr(model, "calls", []))
    return result
