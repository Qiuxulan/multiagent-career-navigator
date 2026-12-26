from dataclasses import dataclass

ROLES = {
    "个人分析": "梳理用户提供的背景、经历和能力，指出需要核实的个人信息。",
    "职业匹配": "比较候选职业方向的职责、要求和个人适配情况。",
    "行业分析": "分析用户提供的行业信息及其对方向选择的影响。",
    "学习规划": "围绕中长期方向提出分阶段学习与项目建议。",
}


@dataclass
class Reply:
    answer: str
    next_role: str = ""
    task: str = ""
    reason: str = ""


def invoke(model, role, task, history):
    if role not in ROLES:
        raise ValueError("未知角色：" + role)
    prompt = (
        "你是" + role + "。" + ROLES[role]
        + "根据用户输入及已有讨论处理当前任务。尚未接入联网、本地检索等工具，"
          "不要声称已查询或核实外部信息。其他角色意见也可能有误。"
          "需要另一角色继续处理时，指定角色、具体任务和转交原因。"
          "可以在获得新信息后再次调用之前的角色。完成讨论时 next_role 填空。"
          "没有新问题时结束，避免重复发言。可选角色：" + "、".join(ROLES)
        + '。只返回 JSON 对象，字段为 answer、next_role、task、reason，值均为字符串。'
    )
    value = model.ask(prompt, {"当前任务": task, "讨论记录": history})
    fields = ("answer", "next_role", "task", "reason")
    if not isinstance(value, dict) or any(not isinstance(value.get(k, ""), str) for k in fields):
        raise ValueError("角色输出字段格式错误")
    if not value.get("answer", "").strip():
        raise ValueError("角色未返回内容")
    reply = Reply(**{k: value.get(k, "").strip() for k in fields})
    if reply.next_role and reply.next_role not in ROLES:
        raise ValueError("转交角色不存在：" + reply.next_role)
    if reply.next_role and (not reply.task or not reply.reason):
        raise ValueError("转交任务缺少具体问题或原因")
    return reply
