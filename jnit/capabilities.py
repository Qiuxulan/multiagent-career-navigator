"""A versioned, evidence-derived skill view and decision checks for the quality agenda."""

import re
from collections import defaultdict
from .proof import I, J, L, P
from .publication import FINAL, admissible, is_final_artifact

# Matching is for routing only. Never infer an ability, grade, or ownership from a hit.
TOPICS = {
    "智能体工程": r"Agent|智能体|工具调用|LangGraph|LangChain|工作流|记忆管理|任务编排",
    "检索增强": r"\bRAG\b|RRF|混合检索|检索增强|知识库|BM25",
    "召回与排序": r"搜索推荐|搜推|推荐(?:算法|系统|模型)|召回|精排|排序模型|pgvector|双塔|NDCG",
    "推荐建模": r"BPR|WRMF|矩阵分解|矩阵因式分解|协同过滤|推荐建模",
    "离线数据处理": r"\bHive\b|Spark|Hadoop|离线特征|离线数据",
    "部署与工程": r"FastAPI|后端|部署|服务化|Docker|微服务|容器化|线上服务",
    "数据库": r"\bSQL\b|JSONB|数据库|MySQL|PostgreSQL|MongoDB",
    "语言与框架": r"Python|C\+\+|Java|TypeScript|PyTorch|TensorFlow|编程语言",
    "模型评测": r"评测|消融|评估|NDCG|准确率|验证集|对照实验",
    "模型训练": r"微调|模型训练|神经网络|大模型训练|预训练|SFT|LoRA",
}
ACTOR = re.compile(
    r"(?:你|本人|用户|同学|候选人|学生|个人)(?:已经|已|可|能|能够|有能力|全程|曾经|曾|确实|具备)?(?:独立|主导|负责|掌握|精通|熟练|实现了|完成了|开发了|编写了)|本人(?:的)?(?:实现|代码|脚本|实测|评估脚本)|(?:已|能|可|由本人)(?:独立(?:完成|实现|开发|承担)|熟练掌握|精通)|可直接免修"
)
LIMIT = re.compile(
    r"未|无证|缺少|不能|不代表|不等|难以|尚|待确认|无法|并非|不支持|不证明|不确定|不推断|仅凭|需核|待核|若|如果|除非|能否|是否|需要|建议|自述|拟|目标|要求|补充|证明不了"
)


def upgrade(text):
    """Only affirmative assertions of present ability/ownership require direct proof."""
    for s in re.split(r"[。；！\n]", text):
        for m in ACTOR.finditer(s):
            before = s[: m.start()]
            after = s[m.end() :]
            if re.match(r"^(?:了|的是|的)?(?:哪|什么|多少|哪些|何种)", after) and re.search(r"[?？]",after):
                continue
            # An unresolved distribution of work is not an affirmative claim about its author.
            if (re.search(r"(?:哪些|哪一|哪几|哪部分|哪段)[^，。；]{0,12}(?:是|由)$",before)
                    and re.search(r"分不清|无法区分|尚不清楚|不明确|不能确定|无法确认|尚未核实",after[:46])):
                continue
            clause = re.split(r"[，,]|但是|然而|不过", before)[-1]
            if re.search(r"(?:指出|说明|写清|说清|写明|明确|标明|证明|核对|确认|标注|澄清|记录|提供)(?:其)?$",clause) and re.search(r"^(?:模块|部分|的模块|范围|的部分|内容)",after):
                continue
            if re.match(r"^(?:代码|过程|结果|分工|测试|贡献)?(?:的)?(?:证据|依据|佐证|记录|凭据)(?:仍然|仍|尚|依然)?(?:缺|不足|未见|不全|没有|待补)",after):
                continue
            if re.search(r"(?:不能作为|不可作为|不作为|不构成|不能视为|不足以认定|不能算作|并不能证明|不能认作|不能推定|并不意味着|不可认定|不可视为|不能直接当作)$",clause):
                continue
            if re.search(r"(?:缺|无|非|不是|不能|不等于|没有|不足以证明|不算|未发现|未核实|不认定|缺乏|不能证明|待查|尚无|还需|不能据此认定|难以证明|不代表)(?:相关|有效|明确|该项目|其|任何|直接|可核验的)?$",clause):
                continue
            if re.search(r"^(?:[^，,。；]{0,24})(?:仅为|仅属|仍是|仍为|属于|标记为|仅是|只是|仅有|系)(?:用户|材料|口播稿)?自述",after):
                continue
            if re.search(r"(?:请|需|先|待|再|须|务必|应|尚需)(?:先)?(?:确认|核实|核对|说明|明确|查明|界定)(?:其|一下)?$",clause) or re.search(r"自述(?:由|为)?$",clause):
                continue
            if re.search(r"(?:岗位|职位|岗|招聘|JD).{0,10}(?:要求|需要|资格|条件)",before,re.I) and not re.search("本人|用户|学生|候选人|同学|你",s[m.start():m.end()]+clause):
                continue
            if re.search(
                "自设验收线[：:]|验收要求[：:]|(?:若|如果|除非|一旦|假如)[^，,]*$",
                before,
            ) and not re.search("[，,](?:则|但|实际)", before):
                continue
            if re.search(
                r"(?:用户自述|材料自述|口播稿自述|自称|用户称|按自述|自述为|若确认|如能证明|能否证明|不支持|不足以支持|不能证明|无法认定|尚未核实|不能据此|缺少|未证实|不等于|待核实|无法确认|未见|需验证|验证是否|待验证|不能确认|未核实|不代表|未经核实|未提供|无证据|无法证明|不能认定|是否|需核实|无法核实|并非|否认|未能证实|尚无证据|不证明|未)(?:[^，,]{0,26})$",
                clause,
            ):
                continue
            if re.search(
                r"(?:确认|证实|核实|证明|显示|验证|可以|通过).*?(?:则|才|后再|再考虑|情况下|时再|方可)",
                clause + after,
            ) and re.search(r"则|方可|才可|后再|时再", after):
                continue
            if re.search(
                r"须附|应附|需补|未附|需附|另附|需提供|举证|二选一|需提交|要求提供|提交记录或|待补|提交记录证明|可提供|补齐|提交本人|提交材料|提供|附上",
                clause[-15:],
            ) and re.search(r"记录|分工|署名|说明|证明|凭证", after[:26]):
                continue
            if re.search(
                r"待核|待证|未证|不明|存疑|未确认|未核实|自述|未能核实|未获证实|缺少证据|仍需|需补证|尚缺|证据不足|没有依据|无法确认|尚未核实",
                re.split("[，,]", after[:42])[0],
            ):
                continue
            return True
    return False


def topics(s):
    return [label for label, pattern in TOPICS.items() if re.search(pattern, s, re.I)]


def live(g, ref):
    return admissible(g, ref) and g.nodes[ref].get("state") not in (
        "pending",
        "tentative",
        "stale",
    )


def type_of(path, quote, origin):
    if re.search("自述|分工|贡献", origin) or re.search(
        r"我(?:负责|设计|独立|对此|主要)|由我|本人承担", quote
    ):
        return "材料自述"
    if re.search(r"任务书|模版|模板|\.pptx", path, re.I):
        return "要求"
    if re.search(r"(?:/test|tests/|check\.|测试脚本)", path, re.I):
        return "测试定义"
    if re.search(r"\.csv$", path, re.I):
        return "数据表"
    if re.search(r"\.(?:py|js|cpp|ts|java|go|sql|ipynb)$", path, re.I):
        return "项目代码"
    if re.search("实测", origin) or re.search(
        r"指标|准确率|NDCG|实际请求|次模型调用|通过率", quote, re.I
    ):
        return "结果报告"
    return "材料描述"


def table(g):
    rows = defaultdict(lambda: dict(个人=[], 岗位=[], 行业=[], 学习=[]))
    bank = {P: "个人", J: "岗位", I: "行业", L: "学习"}
    for ref, n in g.nodes.items():
        if n["kind"] != "judgment" or n["role"] not in bank or not live(g, ref):
            continue
        role = n["role"]
        roots = g.trace(ref)
        if role in (I, J) and not n.get("source"):
            continue
        if role == L and not n.get("calculation"):
            continue
        if role == P and not any(
            g.pages.get(r, {}).get("kind")
            in ("local_file", "self_report", "github_commit")
            for r in roots
        ):
            continue
        quote = n.get("quote") or " ".join(
            g.nodes[x].get("quote", "") for x in n["refs"] if x in g.nodes
        )
        body = n["statement"] + " " + quote
        item = {"id": ref, "简述": n["statement"][:92]}
        if role == P:
            path = g.pages.get(roots[0], {}).get("path", "")
            kind = type_of(path, quote, n.get("provenance") or "")
            if g.pages.get(roots[0], {}).get("kind") == "github_commit":
                kind = "提交记录"
            if g.pages.get(roots[0], {}).get("kind") == "self_report":
                kind = "材料自述"
            item.update(
                类型=kind,
                依据=n.get("provenance") or n.get("state"),
                归属上限="可作方向和学习起点依据，不证明独立贡献"
                if n.get("state")=="assumed" and kind!="材料自述"
                else "自述待核"
                if kind == "材料自述"
                else "限该账号的该文件改动"
                if kind == "提交记录"
                else "只证明材料内容",
            )
        labels = topics(body)
        if (
            "检索增强" in labels
            and "召回与排序" in labels
            and not re.search("推荐|精排|搜推|pgvector|NDCG", body, re.I)
        ):
            labels.remove("召回与排序")
        for skill in labels or (["其他实践"] if role == P else []):
            rows[skill][bank[role]].append(item)
    return dict(rows)


def brief(c):
    board = table(c.graph)
    result = {}
    for k, v in board.items():
        if not v["个人"] and not v["岗位"]:
            continue
        result[k] = {
            side: [
                x["id"] + ("·" + x["类型"] if "类型" in x else "") for x in items[:4]
            ]
            for side, items in v.items()
            if items
        }
    return result


RULES = "用户认可的项目核心参与、已修课程及有引文的合理推断可作为领域基础、方向匹配及学习起点。个人材料和测试只支持对应的项目、课程、测试定义或材料自述，不证明本人独立完成、熟练掌握或可以免修。缺少证据不代表不会。只用同对象原文，岗位要求不能当作个人能力。"


def share(data, history):
    overview=[]
    for artifact in history.get("协作状态",{}).get("artifacts",[]):
        for label in artifact.get("material_overview",[]):
            if label not in overview:overview.append(label)
    if overview:data["可按需深读的资料主题（仅线索，不代表掌握）"]=overview[:40]
    info = history.get("协作状态", {}).get("capabilities")
    if info and history.get("调度指令",{}).get("cooperative"):
        data["归属与用途"] = RULES+" 参考资料仅作背景。只为判断能否跳过练习时先测，不必追加贡献审计。"
        from .context_budget import take
        positions=history["协作状态"].get("positions",{})
        if positions:
            data["最近顾问判断"]={k:dict(版本=v["version"],观点=v["judgment"],依据=v["evidence"])
                              for k,v in positions.items()}
        data["跨顾问能力索引"] = take((dict(能力=k,记录={role:ids[:2] for role,ids in row.items()})
                                     for k,row in info.items() if isinstance(row,dict)),720)
        return data
    if info:
        data["共享能力证据表"] = info
        data["归属与用途"] = RULES
    return data


def decision_check(c, a):
    """Check each dependency rather than counting a single reachable premise as full support."""
    g = c.graph
    valid = [f for f in a["findings"] if live(g, f["id"])]
    refs = {r for f in valid for r in f["evidence_refs"] if live(g, r)}
    owners = {g.nodes[r]["role"] for r in refs}
    text = " ".join(f["statement"] for f in valid)
    missing = []
    if not valid or not re.search(
        r"主推|主选|首选|优先|暂选|主方向|主线|暂不排序", valid[0]["statement"]
    ):
        missing.append("有据的主备选择")
    for role in (P, J, I, L):
        if role not in owners:
            missing.append(role + "的直接判断")
    latest = next(
        (a for a in reversed(c.artifacts) if a.get("learning", {}).get("routes")), None
    )
    current = {
        f["id"] for f in (latest or {}).get("findings", []) if f.get("product") == "L03"
    }
    if (
        not current
        or not current.issubset(refs)
        or not all(g.nodes[r].get("calculation", {}).get("matches") for r in current)
    ):
        missing.append("当前工时表")
    if not re.search(
        "改选|改以|改推|转向|切换|反转|调整为|备选转|改为|改主推|换为|升为主推|升为首选|升为主选|改投", text
    ):
        missing.append("可执行改选条件")
    if not any(
        {P, J} <= {g.nodes.get(r, {}).get("role") for r in f["evidence_refs"]}
        for f in valid
    ):
        missing.append("同时引用个人与岗位的判断")
    # New personal evidence must be addressed explicitly. An event id alone proves receipt only.
    previous = c.artifacts[:c.artifacts.index(a)] if a in c.artifacts else c.artifacts
    shift = next((v for v in reversed(previous) if v["intent"] in
                  ("feedback_repository","feedback_revise_profile","feedback_redesign","feedback_reschedule")),None)
    if shift and shift["role"] == P and not any(x.get("kind") in ("exclude","remove_direction") for x in getattr(c,"active_scopes",[])):
        fresh = {row["id"] for row in shift["findings"] if live(g,row["id"])}
        if fresh and not fresh.intersection(refs):
            missing.append("直接引用最新个人补证并说明保留或调整原因")
    if not a["findings"] or not live(g, a["findings"][0]["id"]):
        missing.append("主备结论待修订")
    from .gap_review import decision_gaps
    missing.extend(decision_gaps(c,a,valid))
    return list(dict.fromkeys(missing))


def quarantine(c, a):
    g = c.graph
    for f in a["findings"]:
        n = g.nodes[f["id"]]
        if n.get("split_from") or n.get("held") or f.get("state") == "superseded":
            continue
        if n.get("plan_spec") or (
            f.get("product") == "L08" and f["statement"].startswith("自设验收线")
        ):
            continue
        if getattr(c,"cooperative",False) and f.get("provenance")=="用户自述":
            continue
        # The exact public quotation can describe what an employer requires
        # ("能独立完成"). It makes no assertion about this user's abilities.
        if (a.get("imported") and a["role"] in (J,I) and n.get("state")=="supported"
                and f.get("quote")==f["statement"] and n.get("source") in g.pages):
            page = g.pages[n["source"]]
            if page.get("url") and f["quote"] in page["text"]:
                continue
        if not upgrade(f["statement"]):
            continue
        # There is no verified authorship source in the current personal ingestion contract.
        # This only limits personal attribution; keep the unmodified raw material for review.
        n.update(held=True, relation="归属越界", disposition="隔离待核")
        f.update(state="tentative", quarantined=True)
        a.setdefault("ownership_blocks", []).append(f["id"])
        a.setdefault("unresolved", []).append(
            f["id"] + " 的贡献归属超出证据，暂不采用。"
        )
        if a.get("issue"):
            issue=next((q for q in g.issues if q.get("result")==f["id"]),None)
            if issue:issue.update(status="withheld",decision="待核",explanation="复核结果的个人归属仍缺证，未用于决策。")
            continue
        refs = []
        for r in f["evidence_refs"]:
            x = g.nodes.get(r, {})
            if x.get("role") == P or a["role"] == P:
                refs.extend(g.trace(r) or ([r] if r in g.pages else []))
        g.issue(
            f["id"],
            "程序",
            "个人贡献缺少直接分工证明，原话被隔离",
            "避免把材料归为独立完成",
            refs[:4],
        )
    if a.get("ownership_blocks"):
        a["brief"] = "部分判断的个人归属需要复核，暂不用于推荐。"
        a["approved_text"] = (
            "\n".join(f["statement"] for f in a["findings"] if live(g, f["id"]))
            or a["brief"]
        )


def schedule(c):
    """Return True while evidence-specific work must run before finalization."""
    g = c.graph
    if g.pending() or any(
        t["status"] in ("pending", "retry_wait", "running") for t in c.tasks.values()
    ):
        return True
    from .goal_loop import turn_target
    target = turn_target(c)
    rows = table(g)
    history = [t.get("board_action") for t in c.tasks.values()]
    plans = [a for a in c.artifacts if a.get("learning", {}).get("routes")]
    justifications = list(
        dict.fromkeys(a["id"] for a in c.valid() if a["id"] in c.refs)
    )

    def request(intent, tag, why, what, refs):
        if tag in history:
            return False
        from .coordinator import Coordinator

        t = Coordinator.add(
            c,
            dict(
                intent=intent,
                question=what,
                reason=why,
                basis_refs=list(dict.fromkeys([r for r in refs if r in c.refs]))[:14]
                or ["USER_GOAL"],
                trigger="blocking_gap" if intent == "verify_skill" else "draft_review",
            ),
            "共同证据表",
        )
        if t:
            t["board_action"] = tag
            return True
        return False

    if plans:
        from .goal_loop import gap_tasks

        if gap_tasks(c):
            return True
    if not plans:
        # Direct feedback and external conflicts have already been handled by the caller.
        targets = []
        for skill, row in rows.items():
            kinds = {i["类型"] for i in row["个人"]}
            if not row["岗位"]:
                continue
            if not kinds or not kinds.intersection({"项目代码", "结果报告", "数据表"}):
                targets.append((0 if kinds else 1, skill, row))
        for _, skill, row in sorted(targets, key=lambda x: x[0]):
            if (
                sum(
                    a["intent"] in ("verify_skill", "revise_profile")
                    for a in c.artifacts
                )
                >= 2
                or len(c.artifacts) >= target - 6
            ):
                break
            refs = [i["id"] for i in row["个人"] + row["岗位"]]
            if request(
                "verify_skill",
                "查证" + skill,
                skill + "岗位要求缺少对应实现或实测依据",
                "聚焦"
                + skill
                + "。回查同一项目的代码、测试执行、实验结果与本人分工。已见材料不用重复，若仍缺证说清边界。岗位样本："
                + row["岗位"][0]["简述"],
                refs,
            ):
                return True
        return False
    plan = plans[-1]
    if sum(
        live(g, f["id"]) and f.get("product") == "L03" for f in plan["findings"]
    ) != len(plan["learning"]["routes"]):
        if request(
            "check_prerequisites",
            "重核排期",
            "最新工时依赖已失效",
            "只核算受影响的先修、工时与可排任务，使用最新获准条件。",
            justifications[-6:],
        ):
            return True
    # Request an extra audit only for material uncertainty or an actual conflict.
    risks = [a for a in c.valid() if a.get("unresolved") or a.get("ownership_blocks")]
    if (risks or any(r["岗位"] and not r["个人"] for r in rows.values())) and len(
        c.artifacts
    ) < target - 2:
        if request(
            "audit_fit",
            "核对能力",
            "存在未决能力或岗位要求，需要交叉核验",
            "复核两方向岗位任务与个人实证是否同一对象，尤其核实贡献、经验资格与样本。验收确需变更时给出具体任务和修订动作并填 change_plan。",
            justifications[-8:],
        ):
            return True
    picked = plan["learning"]["routes"][plan["learning"]["pick"]]
    if (
        picked["cost"]["shortfall"] or any(a.get("change_plan") for a in risks)
    ) and len(c.artifacts) < target - 1:
        if request(
            "audit_plan",
            "核对工时",
            "学习路线超出可用时间或验收依据变化",
            "只在实际存在影响可交付性的矛盾时调整验收。保留计划范围和真实工时，明确预算内最小任务。",
            justifications[-6:],
        ):
            return True
    audits = [
        a
        for a in c.valid()
        if a["intent"] in ("audit_fit", "audit_plan") and a.get("change_plan")
    ]
    if audits and request(
        "revise_path",
        "修订验收",
        "交叉审查提出了会影响实践的修改",
        "按审查给出的任务核对并修改验收或补救，禁止新增无工时的承诺。说明实际变化。"
        + " ".join(a.get("brief", "")[:175] for a in audits),
        [plan["id"]] + [a["id"] for a in audits],
    ):
        return True
    return False


def reference_view(c):
    """Small, live, typed reference menu with guaranteed space for all four roles."""
    g = c.graph
    pool = defaultdict(list)
    last_plan=next((v["id"] for v in reversed(c.artifacts) if v.get("learning",{}).get("routes")),None)
    for a in c.artifacts:
        if a["role"]==L and a["id"]!=last_plan:continue
        for f in a["findings"]:
            ref = f["id"]
            if not live(g, ref):
                continue
            n = g.nodes[ref]
            if (
                n["role"] == P
                and not n.get("source")
                and not any(
                    g.nodes.get(r, {}).get("kind") == "claim" for r in n["refs"]
                )
            ):
                continue
            if n["role"] in (J, I) and not n.get("source"):
                continue
            if n["role"] == L and not (n.get("calculation") or n.get("plan_spec")):
                continue
            desc = n["statement"][:138]
            if n["role"]==J and n.get("source"):
                desc="岗位原名「"+str(g.nodes.get(n["source"],{}).get("title") or "未标明")[:52]+"」"+desc
            if n.get("quote") and n["role"] in (J, I):
                desc += " · " + n["quote"][:98]
            pool[n["role"]].append([ref, desc])
    pool[P].sort(
        key=lambda x: not any(w in x[1] for w in ("账号", "自述", "提交", "改动"))
    )
    return {
        role: (
            items[-5:]
            if role == L
            else (items if len(items) <= 12 else items[:6] + items[-6:])
        )
        for role, items in pool.items()
    }


def limiting_refs(c, a):
    """Quarantine draft findings that silently depend on invalidated judgments."""
    g = c.graph
    if not is_final_artifact(a):
        return
    for f in a["findings"]:
        n = g.nodes[f["id"]]
        if not n.get("held") and not any(
            g.nodes.get(r, {}).get("kind") == "judgment" and not live(g, r)
            for r in f["evidence_refs"]
        ):
            continue
        f["quarantined"] = True
        n["held"] = True


def resume_board(c, turns, evidence):
    # Rehydrate evidence, never copy completed tasks or bill earlier calls again.
    from copy import deepcopy

    ev = deepcopy(evidence)
    g = c.graph
    g.nodes = ev["nodes"]
    g.issues = ev["issues"]
    g.changes = ev["changes"]
    g.events = [g.nodes[x["id"]] for x in ev["observations"]]
    g.reviews = ev["peer_reviews"]
    g.checked = {i for r in g.reviews for i in r["inspected"]}
    g.turn = len(turns)
    if c.policy=="quality":g.recheck_plans(c)
    g.epoch = len(g.events) + sum(v["kind"] == "constraint" for v in g.nodes.values())
    for t in turns:
        for p in t.get("personal", {}).get("sources", []) + t["artifact"].get(
            "sources", []
        ):
            if p.get("id") in g.nodes and p.get("text"):
                g.pages[p["id"]] = deepcopy(p)
        c.context.update(t["artifact"].get("planning_context") or {})
    c.refs = {
        k
        for k, n in g.nodes.items()
        if n.get("state") not in ("withdrawn", "superseded") and not n.get("held")
    }
    c.ref_owner.update({k: n["role"] for k, n in g.nodes.items() if n.get("role")})


def cost_statement(plan):
    """Reports should use the same task minutes as the interactive capacity display."""
    from .report_versions import cut_line

    b = plan["budget"]

    def hours(m):
        h, minutes = divmod(m, 60)
        return (f"{h:g}小时" if h else "") + (
            f"{minutes:g}分钟" if minutes else ""
        ) or "0小时"

    choices = [
        f"{r['name']}需{r['cost']['hours']:g}小时，缺口{r['cost']['shortfall']:g}小时（含缓冲{r['cost'].get('buffer_minutes',0)/60:g}小时）"
        for r in plan["routes"]
    ]
    r = plan["routes"][plan["pick"]]
    parts = cut_line(
        dict(
            budget=b, schedule=r["cost"]["schedule"], tasks=plan["shared"] + r["tasks"]
        )
    )
    if not parts:
        return ""
    done = "、".join(t["id"] for t in parts["finish"]) or "无"
    later = "、".join(t["id"] for t in parts["defer"])
    progress = "，".join(
        f"{t['id']}可排{hours(t['inside'])}，余{hours(t['later'])}延期"
        for t in parts["progress"]
    )
    status = "已确认" if set(b.get("confirmed", [])) >= {"weeks", "weekly"} else "暂按"
    return (
        f"{status}{b['weeks']}周、每周{b['weekly']:g}小时，共{b['available']:g}小时。"
        + "。".join(choices)
        + f"。{r['name']}可完整排入{done}。"
        + (progress + "。" if progress else "")
        + (f"预算内完全未开始的任务为{later}。" if later else "")
    )


def bind_budget(c, a):
    if not is_final_artifact(a):
        return
    last = next(
        (v for v in reversed(c.artifacts) if v.get("learning", {}).get("routes")), None
    )
    if not last:
        return
    refs = [
        f["id"]
        for f in last["findings"]
        if f.get("product") == "L03" and live(c.graph, f["id"])
    ]
    if len(refs) != len(last["learning"]["routes"]):
        return
    text = cost_statement(last["learning"])
    if not text:
        return
    row = next(
        (
            f
            for f in a["findings"][1:]
            if re.match(
                r"^(?:工时|预算|排期|可行工时|学习方案|学习工时)", f["statement"]
            )
        ),
        None,
    )
    if row and not c.graph.nodes[row["id"]].get("held"):
        a["budget_original"] = row["statement"]
        row.update(statement=text, evidence_refs=refs, state="assumed")
        c.graph.nodes[row["id"]].update(
            statement=text, refs=refs, state="assumed", disposition="按当前工时表核定"
        )
    else:
        ref = a["id"] + "Fcost"
        a["findings"].append(
            dict(id=ref, statement=text, evidence_refs=refs, state="assumed")
        )
        c.refs.add(ref)
        c.ref_owner[ref] = a["role"]
        c.graph.nodes[ref] = dict(
            id=ref,
            kind="judgment",
            statement=text,
            role=a["role"],
            refs=refs,
            turn=c.graph.turn,
            state="assumed",
            disposition="按当前工时表核定",
            relation="计算",
        )
        c.graph.nodes[a["id"]]["refs"].append(ref)
