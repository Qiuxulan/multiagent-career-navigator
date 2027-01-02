"""Evaluate delivery requirements at every turn, including incremental revisions."""

import re
from .proof import P, J, I, L
from .publication import FINAL, is_final_artifact


def turn_target(c):
    """Reserve closing turns for delivery, only bound optional probing."""
    changes = {t["event"] for t in c.tasks.values() if t.get("event")
               and t.get("kind") == "direction" and t["status"] != "replaced"}
    return 15 + 4 * len(changes)


def feedback_plan(c, ev, last):
    from .live import targets
    from .learning import budget

    kind = ev["kind"]
    if kind in ("mute","clarify_scope"):return [(ev["owner"],"boundary")]
    if kind in ("exclude","remove_direction","preference","restore"):
        plan = [(ev["owner"],"boundary")]
        if kind=="restore":plan.append((P,"revise_profile"))
        if last:
            if kind in ("exclude","remove_direction"):plan.append((L,"apply_scope"))
            elif kind=="restore":plan.append((L,"redesign"))
            elif "time" in ev.get("intents",[]):plan.append((L,"reschedule"))
            plan.append((J,"impact"))
        return plan
    if kind not in ("ownership", "repository", "direction"):
        return targets(kind, ev["owner"], bool(last))
    if kind == "direction":
        # Keep the personal facts. Re-open job requirements, context and the project itself.
        return [
            (J, "compare_roles"),
            (I, "compare_industries"),
            (L, "redesign"),
            (J, "impact"),
        ]
    plan = [(P, "repository" if kind == "repository" else "revise_profile")]
    if last:
        if "time" in ev.get("intents",[]) and budget(ev["text"],last["budget"])==last["budget"]:ev["same_budget"]=True
        if (
            "time" in ev.get("intents", [])
            and budget(ev["text"], last["budget"]) != last["budget"]
        ):
            plan.append((L, "reschedule"))
        plan.append((J, "impact"))
    return plan


def attach_declaration(reply, t):
    # Acknowledgement is a distinct typed fact. Never promote a paraphrase into authorship.
    art = reply.artifact
    statement = re.split(r"[。；\n]", t["question"])[0][:210]
    explicit = re.search("自述|(?:用户|本人|我).{0,12}(负责|参与|独立|完成|实现|写的|做的|写过)|队友负责|自己完成", statement)
    responding = t.get("reply_key") and t.get("kind")=="ownership" and not re.search(r"[?？]",statement)
    if (explicit or responding) and not re.match("待核实|若|如果|假设", statement):
        if t.get("cooperative"):
            statement=re.split(r"[。；\n]\s*(?=请|帮我|希望|麻烦|建议|之前|能否|能不能|你|哪些)",t["question"],maxsplit=1)[0][:360].strip().removeprefix("补充一下，")
        original_quote=statement
        if responding and t.get("reply_to"):
            topic=t.get("subject") or t["reply_to"][:130]
            statement=f"针对「{topic}」的回复（仅回复为自述）　"+statement
        line = ("本人说明　" if t.get("cooperative") else "用户自述（尚未独立验证）　") + statement
        src = t["id"] + "Self"
        art.setdefault("sources", []).append(
            dict(
                id=src,
                kind="self_report",
                title="用户授权共享的陈述",
                text=original_quote,
                path="用户陈述",
            )
        )
        art["findings"].insert(
            0,
            dict(
                statement=line,
                quote=original_quote,
                evidence_refs=[src],
                state="supported",
                provenance="用户自述",
            ),
        )
        art["changes"] = [line] + art.get("changes", [])
        if t.get("cooperative"):
            art["brief"]=art.get("brief") or "分工已经更新，我会按你实际负责的部分整理项目经验。"
        else:
            art["brief"] = line
        art["status"] = "done"
        reply.answer = line + "\n" + reply.answer
    if not art["findings"]:
        note = "已完成本轮补查，未找到新增可归属的材料，沿用既有证据并保留未知项。"
        art["findings"].append(
            dict(statement=note, evidence_refs=[t["event"]], state="tentative")
        )
        art.update(status="done", brief=note)


def target(plan, text):
    # None means that the plan remains an illustration, not a career ranking.
    if re.search("暂不排序|暂不定|并列|不分主次|暂不推荐|暂缓排序", text[:50]):
        return None
    head = re.split("备选|次选|备方向|备为|，|。|；", text)[0]
    for idx, r in enumerate(plan["routes"]):
        if r["name"] in head:
            return idx
    for term in ("智能体", "搜推|搜索推荐|推荐算法", "后端", "数据分析", "数据工程"):
        if re.search(term, head):
            for i, r in enumerate(plan["routes"]):
                if re.search(term, r["name"]):
                    return i
    return None


def current(c):
    plan = next(
        (a for a in reversed(c.artifacts) if a.get("learning", {}).get("routes")), None
    )
    final = next((a for a in reversed(c.artifacts) if is_final_artifact(a)), None)
    return plan, final


def gap_tasks(c):
    """Once a recommendation exists, only reopen a decision touched by new evidence."""
    from .capabilities import live, decision_check
    from .coordinator import Coordinator

    plan, final = current(c)
    if not plan or not final:
        return False
    if c.scoped and all(t.get("kind") in ("question","mute","clarify_scope") for t in c.tasks.values()):
        return False
    if c.graph.pending() or any(
        t["status"] in ("pending", "running", "retry_wait", "failed")
        for t in c.tasks.values()
    ):
        return True
    gaps = decision_check(c, final)
    first = next(iter(final["findings"]), {})
    dest = (
        target(plan["learning"], first.get("statement", ""))
        if first and live(c.graph, first["id"])
        else None
    )
    newer = c.artifacts[c.artifacts.index(final) + 1 :]
    different = dest is not None and dest != plan["learning"]["pick"]
    if different:
        gaps.append("职业主线与项目排期不同")
    if any(a.get("issue") and a.get("verdict") in ("修订", "撤回") for a in newer):
        gaps.append("有新核验结果，需要确认是否改变推荐")
    if not gaps:
        return True
    action = "align" if different else "repair"
    if sum(t.get("repair") == action for t in c.tasks.values()) >= (
        1 if different else 2
    ):
        return True
    refs = [a["id"] for a in [plan, final] + newer if a["id"] in c.refs]
    if not refs:
        return True
    t = Coordinator.add(
        c,
        dict(
            intent="revise_path" if different else "revise_candidates",
            question=(
                "将主线同步至"
                + plan["learning"]["routes"][dest]["name"]
                + "，保留可用的工时和未受影响的任务。"
                if different
                else "只修复有问题的结论，遵守核验结果；不可用的引用不得重用。"
                + "、".join(gaps)
            ),
            reason="交付缺口：" + "、".join(gaps),
            basis_refs=list(dict.fromkeys(refs)),
            trigger="evidence_conflict",
        ),
        "交付核查",
    )
    if t:
        t["repair"] = action
        if different:
            t["align_pick"] = dest
    return True


def status(c):
    from .capabilities import decision_check, live

    p, f = current(c)
    missing = []
    if p and f:
        missing = decision_check(c, f)
        if f.get("peer_gap"):missing.append(f["peer_gap"])
        if f["findings"] and live(c.graph, f["findings"][0]["id"]):
            pick = target(p["learning"], f["findings"][0]["statement"])
            if pick is not None and pick != p["learning"]["pick"]:
                missing.append("职业建议和学习主线不一致")
    else:
        missing.append("缺少学习方案或职业决策")
    return list(dict.fromkeys(missing))


def annotate(result):
    """Keep per-revision links independent of the presentation order."""
    report = result["report"]
    c = result["coordination"]
    acts = c["artifacts"]
    j = next((a for a in reversed(acts) if is_final_artifact(a)), None)
    if not j:
        return
    nodes = c["evidence"]["nodes"]
    first = next(iter(j["findings"]), {})
    node = nodes.get(first.get("id"), {})
    valid = bool(node.get("leaves")) and not node.get("held") and node.get("state") not in ("withdrawn","tentative","pending","superseded","stale")
    tentative = not valid or re.search(
        "并列|暂不排序|暂无足够|条件性|试做顺序|待核实|主选依据强度不足", first.get("statement", "")
    )
    report["decision_state"] = dict(
        ref=first.get("id"),
        published=valid and not c["completion_gaps"] and result["status"]=="completed",
        conditional=bool(tentative),
        gaps=c["completion_gaps"],
        status=result["status"],
    )
    for s in report["sections"]:
        if s["role"] == P:
            latest_git = next((a for a in reversed(acts) if a["intent"] == "feedback_repository"), None)
            if latest_git and any(item["records"] for item in latest_git.get("github", [])):
                # Keep earlier requests visible as history without labelling them as current gaps.
                n = int(latest_git["id"][1:])
                previous = {msg for a in acts if a["role"] == P and int(a["id"][1:]) < n
                            for msg in a.get("unresolved", []) if isinstance(msg,str) and re.search(r"提交记录|仓库链接|GitHub 链接",msg)}
                latest = set(latest_git.get("unresolved",[]))
                s["limitations"] = [msg for msg in s["limitations"] if msg not in previous or msg in latest]
                if previous:
                    s["changes"] = list(dict.fromkeys(s["changes"]+["已补查公开仓库，仅列出的文件有本次核查记录。其他项目和个人分工仍需分别核实。"]))
        if s["role"] == J and not valid:
            s["summary"] = "当前主备建议仍待核验。以下保留可追溯的岗位要求和差距。"
        if s["role"] == L and tentative and s["data"].get("routes"):
            s["data"]["chosen"] = ""
            s["summary"] = (
                "暂未确定职业主线。以下以"
                + next(
                    (
                        a["learning"]["routes"][a["learning"]["pick"]]["name"]
                        for a in reversed(acts)
                        if a.get("learning", {}).get("routes")
                    ),
                    "候选路线",
                )
                + "为排期示例，供比较用。"
            )

def prior_turns(context,old):
    from copy import deepcopy
    ledger=old.get('coordination',{}).get('artifacts',[])
    mapping={(t["artifact"].get("task_id"),t.get("turn")):t for t in context if t.get("artifact")}
    carried=[]
    imports = {t["artifact"]["task_id"]: t for t in old.get("imports", [])}
    for a in ledger:
        if a.get("imported") and a["task_id"] in imports:
            carried.append(dict(imports[a["task_id"]], artifact=deepcopy(a)))
            continue
        key=(a["task_id"],int(a["id"][1:]))
        if key not in mapping:return []
        carried.append(dict(mapping[key],artifact=deepcopy(a)))
    return carried
