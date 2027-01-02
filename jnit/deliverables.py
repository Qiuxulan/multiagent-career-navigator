"""Validated public turns and deterministic report assembly. No extra model calls."""
import json
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError
from referencing import Registry, Resource

from .advisors import ROLES, TITLES
from .dispatch_rules import SCENARIOS
from .model import mask_contacts
from .site_search import PRODUCTS
from .learning_resources import fee_evidence

SCHEMAS = Path(__file__).with_name("schemas")
TOPICS = {
    "personal": {"背景": "background", "项目": "projects", "知识": "knowledge", "论文": "papers", "其他": "other"},
    "career": dict(zip((f"J{i:02}" for i in range(1,9)),
                       "directions jobs duties eligibility skills fit gaps decision".split())),
    "industry": dict(zip((f"I{i:02}" for i in range(1,11)),
                         "mapping scope cases market impact demand technology risks decision verification".split()))
}
_SCORE = re.compile(r"(?:匹配度|匹配率|适配度|契合度|推荐度|推荐指数|推荐概率|置信度|成熟度|胜任度|录用概率|能力评分|综合评分)"
                    r"[\s*：:为约达是高出估计仅有相当于=]{0,12}\d+(?:\.\d+)?\s*(?:[%％]|分|/\d+)?")
_REF = re.compile(r"(?<![A-Za-z0-9])A\d+F(?:\d+Q?|cost)(?:[/、,]A\d+F(?:\d+Q?|cost))*(?:的)?")


@lru_cache(maxsize=1)
def validator():
    registry = Registry()
    for path in SCHEMAS.glob("*.schema.json"):
        spec = json.loads(path.read_text(encoding="utf8"))
        registry = registry.with_resource(spec["$id"], Resource.from_contents(spec))
        if path.name == "message.schema.json":
            message = spec
    return Draft202012Validator(message, registry=registry)


def clean(text):
    if not isinstance(text, str):
        return ""
    text = re.sub(r"(?<![A-Za-z])[a-zA-Z]:[\\/][^\n，；。]+", "本地材料", text)
    return mask_contacts(_SCORE.sub("该项缺少可核实的评分依据", text)).strip()


def strings(values):
    if not isinstance(values,(list,tuple)):
        return []
    return list(dict.fromkeys(clean(v) for v in values if clean(v)))


def link(value):
    if isinstance(value,str) and re.fullmatch(r"https?://[^\s<>]+",value,re.I):
        try:
            p = urlsplit(value)
            if p.hostname and not p.username and not p.password:
                return value
        except ValueError:
            pass
    return ""


def public_text(text):
    """Hide internal citations without leaving punctuation or broken conjunctions."""
    ref = r"A\d+F(?:\d+Q?|cost)"
    refs = ref + r"(?:(?:[，,、 ]+|和|及|与)" + ref + r")*"
    text=re.sub(r"[（(]"+refs+r"[)）]", "", text)
    text=re.sub(r"([（(])"+refs+r"(?=为|是|仅|属)",r"\1这些材料",text)
    text=re.sub(r"(采纳|参考|结合|依据|根据|对照|核对|来自|同意|基于|使用|回应)\s*"+refs,
                r"\1前面的核查结果",text)
    text=re.sub(refs,"",text)
    return re.sub(r"[、，]+([，。；])",r"\1",text)


def evidence_grade(f, claim, quote):
    origin = (claim or {}).get("provenance") or f.get("provenance")
    state = (claim or {}).get("status") or f.get("state")
    if re.search(r"(?:口播稿|材料|报告)自述", f.get("statement","")) and (claim or f.get("provenance") or f.get("quote")):
        return "自述","仅核查了材料中的表述，未独立复测"
    if state=="self_reported" or str(origin).endswith("自述"):
        return "自述", origin or "个人陈述，尚待作品核查"
    if state=="supported" and quote and origin!="参考资料":
        return "原文支持", origin or "已定位引文，适用范围见原页"
    if state=="inferred" and f.get("state")=="assumed" and quote:
        return "合理推断", origin or "仅用于方向与起点判断"
    if state=="assumed" and claim:
        return "约定", origin or "采用用户对材料的说明"
    if state=="assumed" and str(f.get("product")).startswith("L"):
        return "估算", "用于规划或验收，非企业硬门槛"
    if state=="assumed" and f.get("evidence_refs"):
        return "审查意见", "根据所列上游判断作出的建议"
    return "待核实", origin or "保留限制，尚缺直接证据"


def fields(item, names):
    return {k:clean(item.get(k)) for k in names.split()}


def learning_data(a, rows):
    p = a.get("learning") or {}
    routes = p.get("routes") or []
    r = routes[p["pick"]] if routes else {}
    b = p.get("budget")
    compare = "L03" in (a.get("products") or []) and "L04" not in a["products"]
    tasks = [] if compare else p.get("shared",[]) + r.get("tasks",[])
    resources = []
    for item in p.get("resources",a.get("resources",[])):
        url = link(item.get("url"))
        if not url or not item.get("quote"):
            continue
        resources.append(dict(id=item["id"],url=url,fee=fee_evidence(item.get("fee") or "") or "待核实",
                              hours=item.get("hours") if item.get("time_quote") else None,
                              **fields(item,"title chapter use alternative time_quote")))
    return dict(
        budget={k:b[k] for k in ("weeks","weekly","reserve","available","confirmed")} if b else None,
        routes=[dict(**fields(t,"name goal risk"),hours=t["cost"]["hours"],minimum_weeks=t["cost"]["weeks"],
                     shortfall=t["cost"]["shortfall"],minutes=t["cost"]["components"],
                     buffer_minutes=t["cost"]["buffer_minutes"],deferred=strings(t.get("deferred")),
                     original_minutes=t.get("original_minutes")) for t in routes],
        chosen=clean(r.get("name")), project=clean(r.get("project")), switch=clean(p.get("switch")),
        diagnosis=[dict(refs=strings(s.get("refs")), **fields(s,"name state why diagnose fail"))
                   for s in p.get("skills",[])],
        tasks=[dict(minutes=sum(t["minutes"]), refs=strings(t.get("refs")),
                    **fields(t,"id name output gate fail")) for t in tasks],
        schedule=[] if compare else r.get("cost",{}).get("schedule",[]),
        resources=resources,
        checks=[fields(t,"task verdict reason next") for t in p.get("reviews",[])],
        review=[f["id"] for f in rows if f["topic"]=="交叉审查"])


def brief(turn, rows, data, limits):
    a = turn["artifact"]
    if a.get("event") and a.get("brief"):return clean(a["brief"])[:220]
    if turn["role"] == "个人分析" and rows:
        sample = rows[0]
        lead = {"自述":"根据你的自述，","原文支持":"我从材料里查到，","约定":"按你对材料的说明，"}.get(sample["grade"],"这条经历还需要确认，")
        text = lead + sample["claim"].rstrip("。")+"。"
        if all(r["grade"]=="自述" for r in rows):
            text += "目前这些经历主要来自自述，建议用本人负责的代码、分工记录或测试结果进一步核实。"
        elif limits:
            text += limits[0]
    elif data.get("routes"):
        options = data["routes"]
        b = data["budget"]
        text = ("按你给出的时间，" if {"weekly","weeks"}.issubset(b["confirmed"]) else "先按试算条件，")
        text += "、".join(f'{r["name"]}约需 {r["hours"]:g} 小时' for r in options)+"。"
        selected = next(t for t in options if t["name"]==data["chosen"])
        text += f'按每周 {b["weekly"]:g} 小时，{data["chosen"]}至少需要 {selected["minimum_weeks"]} 周。'
        if selected["shortfall"]:
            text += f'比 {b["weeks"]} 周预算多 {selected["shortfall"]:g} 小时。'
        if data["checks"]:
            count = sum(v["verdict"]=="材料通过" for v in data["checks"])
            text = f'{count} 项有材料支持，未实际运行代码。'+text
        elif a.get("intent")=="draft_path" and data["tasks"]:
            first = data["tasks"][0]
            text = "建议从"+first["name"]+"开始，先交付"+first["output"].rstrip("。")+"。"
            if data["resources"]:
                text += f'我整理了 {len(data["resources"])} 份有原文的学习资源，具体章节和备选练习放在计划里。'
            else:
                text += "这轮没有拿到能核实的学习资源，先保留本地练习。"
        elif a.get("intent")=="finalize_plan" and data["project"]:
            text = "建议先做"+data["project"].rstrip("。")+"。"+text
    elif data.get("resources"):
        text = f'查到 {len(data["resources"])} 份有原文的资源。可以先看「{data["resources"][0]["chapter"]}」，配合附件里的练习。'
    else:
        text = clean(a.get("brief")) or clean(turn.get("answer")).split("###")[0]
        text = re.sub(r"[（(](?:依据|见)?[A\dFQ、,，/与和及 ]+[）)]","",text)
        text = _REF.sub("",text)
        text = re.sub(r"（[、，, /]+","（",text)
        text = re.sub(r"（[、，, /]*待验证）","（待验证）",text)
        text = re.sub(r"（[、，, /]*）","",text)
        text = re.sub(r"^(?:结论|核查结论|本轮结论)[：:]\s*","",text)
        text = re.sub(r"[#*\x60]+","",text).strip()
    text = " ".join(clean(text).split())
    if not text:
        text = limits[0] if limits else "这轮还缺少能支持判断的材料。"
    if len(text)>180:
        end = max(text.rfind(c,0,180) for c in "。！？")
        text = text[:end+1] if end>=30 else text[:176]+"…"
    return text


def build_message(turn, ledger=None):
    """Only public fields are projected, without private inbox, raw paths and provider logs."""
    role = turn["role"]
    key = ROLES[role]
    a = ledger if ledger is not None else turn.get("artifact",{})
    number = turn["turn"]
    intent = a.get("intent") or "single"
    public = {s["id"]:s for s in a.get("sources",[]) if s.get("id") and link(s.get("url"))}
    claims = {c["id"]:c for c in turn.get("personal",{}).get("claims",[]) if c.get("id")}
    rows, referenced = [], set()
    data = {k:[] for k in TOPICS.get(key,{}).values()}
    for idx,f in enumerate(a.get("findings",[]),1):
        if (a.get("cooperative") and f.get("proof_gap")) or f.get("state")=="superseded" or f.get("quarantined") or not clean(f.get("statement")):
            continue
        fid = f.get("id") or f"A{number}F{idx}"
        refs = strings(f.get("evidence_refs"))
        claim = next((claims[r] for r in refs if r in claims),None) if key=="personal" else None
        if claim and claim.get("status") in ("stale","superseded"):
            continue
        code = f.get("product") or ""
        if key=="personal":
            topic = (claim or {}).get("dimension") or "其他"
            data[TOPICS[key].get(topic,"other")].append(fid)
        elif key in TOPICS:
            field = TOPICS[key].get(code,"decision")
            topic = PRODUCTS[code][0] if code in TOPICS[key] else "交叉审查"
            data[field].append(fid)
        else:
            topic = {"L03":"投入比较","L05":"学习资源","L06":"项目","L08":"验收"}.get(code,"交叉审查")
        quote = (claim or f).get("quote") or ""
        if not claim and quote:
            quote = next((quote for r in refs if r in public and quote in public[r].get("text","")),"")
        grade,basis = evidence_grade(f,claim,quote)
        referenced.update(refs)
        rows.append(dict(id=fid,topic=topic,claim=clean(f["statement"]),grade=grade,basis=basis,
                         refs=refs,quote="" if claim else clean(quote)))
    if key=="learning":
        data = learning_data(a,rows)
    limits = strings([*(a.get("unresolved") or []),*(a.get("caveats") or [])])
    changes = strings([*(a.get("changes") or []),*(a.get("decisions") or {}).values()])
    if data.get("routes") and any(t["shortfall"] for t in data["routes"]):
        changes = [c for c in changes if not re.search("压缩到|压缩至|均可覆盖",c)]
    sources = [dict(id=k,title=clean(s.get("title")),url=link(s["url"]),date=clean(s.get("date")))
               for k,s in public.items() if k in referenced]
    requests = []
    for v in turn.get("dispatch_proposals") or []:
        if not isinstance(v,dict) or not isinstance(v.get("intent"),str) or v["intent"] not in SCENARIOS:
            continue
        if clean(v.get("question")) and clean(v.get("reason")):
            requests.append(dict(role=SCENARIOS[v["intent"]][0],question=clean(v["question"]),
                                 impact=clean(v["reason"]),refs=strings(v.get("basis_refs"))))
    status = a.get("status","partial")
    retired = any(f.get("state")=="superseded" for f in a.get("findings",[]))
    if retired:
        limits.append("本轮有判断已由更新的材料替代，旧判断只保留在原始发言中。")
    if not rows and not data.get("routes") and not data.get("resources") and status=="done":
        status = "partial"
    summary = brief(dict(turn,artifact=a),rows,data,limits)
    if retired:
        summary = "原有判断已调整。" + (rows[0]["claim"][:155] if rows else "本轮证据已被替代，请以更新后的复核结果为准。")
    message = dict(version=1,agent=key,role=role,title=TITLES[role],turn=number,
                   task_id=a.get("task_id") or f"single-{number}",intent=intent,status=status,
                   summary=summary,findings=rows,data=data,
                   sources=sources,limitations=limits,changes=changes,review_requests=requests)
    validator().validate(message)
    return message


def publish(turn, ledger=None):
    # A malformed display field must not interrupt the main discussion.
    try:
        turn["message"] = build_message(turn, ledger)
    except (ValidationError, KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        turn["delivery_error"] = type(exc).__name__
        turn["message"] = build_message(dict(role=turn["role"],turn=turn["turn"],answer="本轮交付格式异常，请展开查看原记录。",
                                             artifact={"status":"partial","unresolved":["暂不采用本轮结论，需复核原记录。"]}))

    art=ledger or turn.get("artifact") or {}
    if art.get("conversation") and not art.get("publication",{}).get("omitted") and not art.get("ownership_blocks"):
        turn["chat_text"]=art["conversation"]
        turn["message"]["summary"]=turn["chat_text"]
        return
    if art.get("independent"):
        doc=art["independent"]
        turn["chat_text"]=(doc["lead"].rstrip("。")+"。"+doc["next"])[:410]
        turn["message"].update(summary=doc["lead"][:175] or doc["title"],title=doc["title"])
        return
    if art.get("cooperative"):
        text=clean(art.get("speaker_text"))
        import re
        text=public_text(text)
        if art.get("publication") and not art.get("council"):
            picked=next((f for f in art["findings"] if f.get("dimension")=="choice" and f["id"] not in art["publication"]["omitted"]),None)
            if picked and (re.search(r"\d+\s*(?:小时|周|h\b)",text,re.I) or art.get("changes") and any("排期切换" in s for s in art["changes"])) and not art.get("reused_from"):
                text=clean(picked["statement"])
        if not text or art.get("publication",{}).get("omitted") or (not art.get("issue") and not art.get("speaker_text") and any(f.get("quarantined") for f in art.get("findings",[]))):
            text=next((clean(f.get("claim")) for f in turn["message"].get("findings",[]) if f.get("grade")!="待核实"),"")
        if not text and art.get("learning",{}).get("routes"):
            from .council import plan_line
            text=plan_line(art["learning"],art.get("intent") in ("draft_path","feedback_redesign"))
        if text:
            text=re.sub(r"。{2,}","。",text.replace("方向路线","方向").replace("路线路线","路线"))
            turn["chat_text"]=text
            turn["message"]["summary"]=text[:180]
        return
    from .group_voice import publish_line
    publish_line(turn)


def assemble(result):
    """Per-role current view. Preserve reviewed source evidence, avoid repeating drafts."""
    ledger = {a["task_id"]:a for a in result.get("coordination",{}).get("artifacts",[])}
    messages = []
    for t in result["turns"]:
        current = ledger.get(t.get("artifact",{}).get("task_id"))
        if "message" not in t or (current and (current!=t.get("artifact") or result.get("coordination",{}).get("policy")=="quality")):
            publish(t,current)
        messages.append(t["message"])
    sections = []
    for role in ROLES:
        owned = [m for m in messages if m["role"]==role]
        if not owned:
            continue
        # A review never replaces the complete plan or the business report it examined.
        main = [m for m in owned if not m["intent"].startswith("audit_") and m["intent"] not in ("feedback_respond","feedback_confirm")
                and (m["findings"] or m["data"].get("routes") or m["data"].get("resources"))]
        if role=="学习规划":
            main=[m for m in main if m["data"].get("routes")] or [m for m in main if m["intent"]!="verify_claim"] or main
        elif role=="职业匹配":
            main=[m for m in main if m["intent"] in ("finalize_recommendation","revise_candidates","feedback_impact")] or [m for m in main if m["intent"]!="verify_claim"] or main
        else:
            main=[m for m in main if m["intent"]!="verify_claim"] or main
        lead = (main or owned)[-1]
        history = [m for m in owned if role!="学习规划" or m is lead or m["intent"]=="audit_plan"]
        if role=="职业匹配" and result.get("coordination",{}).get("policy")=="quality":
            replaced={"finalize_recommendation","revise_candidates","feedback_impact","audit_fit","feedback_respond"}
            history=[m for m in history if m is lead or m["intent"] not in replaced]
        findings = {f["id"]:f for m in history for f in m["findings"]}
        sources = {s["id"]:s for m in history for s in m["sources"]}
        data = dict(lead["data"])
        if role!="学习规划":
            data = {k:strings([r for m in history for r in m["data"][k] if r in findings]) for k in data}
        else:
            data["review"] = [r["id"] for r in findings.values() if r["topic"]=="交叉审查"]
        section = dict(agent=lead["agent"],role=role,title=lead["title"],summary=lead["summary"],
                       turns=[m["turn"] for m in owned],findings=list(findings.values()),data=data,
                       sources=list(sources.values()),changes=strings([c for m in history for c in m["changes"]]),
                       limitations=strings([v for m in history for v in m["limitations"]]),
                       reviews=[dict(turn=m["turn"],summary=m["summary"]) for m in owned if m["intent"].startswith("audit_")])
        if result.get("mode")=="single":
            doc=next((t["artifact"]["independent"] for t in reversed(result["turns"]) if t["role"]==role and t.get("artifact",{}).get("independent")),None)
            if doc:section["independent"]=doc
        sections.append(section)
    # Include a compact read-only archive for references omitted from the current cards.
    displayed={f["id"] for s in sections for f in s["findings"]}
    archive=[dict(id=f["id"],claim=f["claim"],refs=f["refs"],grade=f["grade"],turn=m["turn"])
             for m in messages for f in m["findings"] if f["id"] not in displayed]
    for t in result["turns"]:
        a=t.get("artifact",{})
        for f in a.get("findings",[]):
            if f.get("state")=="superseded":
                archive.append(dict(id=f["id"],claim=f["statement"],refs=f["evidence_refs"],
                                    grade="已替代",turn=t["turn"],replaced_by=f.get("replaced_by")))
    return dict(version=1,status=result["status"],sections=sections,archive=archive,
                missing=[r for r in ROLES if not any(m["role"]==r for m in messages)] if result.get("mode")=="group" else [],
                incomplete=[t["turn"] for t in result["turns"] if "delivery_error" in t])
