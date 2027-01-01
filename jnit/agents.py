from dataclasses import dataclass, field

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
    personal: dict = field(default_factory=dict)
    artifact: dict = field(default_factory=dict)
    dispatch_proposals: list = field(default_factory=list)


def invoke(model, role, task, history, personal=None, dispatch=None):
    if role not in ROLES:
        raise ValueError("未知角色：" + role)
    if role == "个人分析" and personal is not None:
        if history.get("_independent") and getattr(personal, "local_profile", None):
            from .profiles import local_reply
            return local_reply(personal.local_profile)
        if history.get("_independent") and getattr(personal, "previous_profile", None):
            from .profiles import rewrite_resume
            edited = rewrite_resume(model, task, personal.previous_profile)
            if edited:
                return edited
        reply=personal.analyze(model, task, history)
        if history.get("_independent") and not dispatch and hasattr(model,"ask_bounded"):
            from .independent import profile
            return profile(model,task,personal,reply)
        return reply
    if role == "学习规划" and (dispatch or {}).get("intent")!="audit_plan":
        from .learning import learning,course_only
        if not dispatch and history.get("_independent") and not course_only(task) and personal:
            from .independent import study_input,study_product
            ev,witness=study_input(personal,task)
            reply=learning(model,task,dict(history,_study=ev,_witness=witness),dispatch)
            return study_product(reply,ev,witness)
        if dispatch and dispatch.get("intent")=="draft_path" and getattr(personal,"shared_profile",None):
            history=dict(history,_route_candidates=getattr(personal,"route_candidates",[]))
        return learning(model,task,history,dispatch)
    if dispatch and dispatch["intent"] in ("audit_plan","audit_fit","audit_recommendation","finalize_recommendation","revise_candidates"):
        from .team import review
        return review(model,history,dispatch)
    prompt = (
        "你是" + role + "。" + ROLES[role]
        + "根据用户输入及已有讨论处理当前任务。允许联网检索公开资料。"
          "仅在收到检索结果后才能声称查到资料。其他角色意见也可能有误。"
          "需要另一角色继续处理时，指定角色、具体任务和转交原因。"
          "可以在获得新信息后再次调用之前的角色。完成讨论时 next_role 填空。"
          "没有新问题时结束，避免重复发言。可选角色：" + "、".join(ROLES)
        + '。只返回 JSON 对象，字段为 answer、next_role、task、reason，值均为字符串。'
    )
    from .dispatch_rules import dispatch_prompt
    if dispatch:
        prompt += dispatch_prompt(dispatch)
    research = role in ("职业匹配", "行业分析")
    if research and not dispatch and history.get("_independent") and hasattr(model,"ask_bounded"):
        from .market import standalone
        return standalone(model,role,task,history)
    if research:
        from .site_search import run_research
        value = run_research(model, role, task, history, dispatch, prompt)
    else:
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
    if research:
        reply.artifact = value["artifact"]
        proposals = value.get("dispatch_proposals", [])
        reply.dispatch_proposals = proposals if isinstance(proposals, list) else []
        return reply
    return reply
