"""A semantic interpretation may propose edits, never manufacture numeric values."""
import re

from .study_time import budget
from .proof import J, L

SCHEMA = """
额外返回 conditions 数组，每项含 domain（preparation 准备预算、eligibility 岗位资格与到岗、history 既往经历、scenario 假设试算）、quote（本条消息中能独立表达条件的连续原话，保留时间对象）。只提用户本人新确认的事实。不要把实习持续期、到岗日期、工作日出勤、历史投入当作准备周期。回答某位顾问的追问时优先解释原问题，含多个条件分别抽取。岗位条件更新可用 kind=eligibility。仅解释、预测、假设不写入预算。若能从原问题确定项目，用 subject 返回原提问中项目名原文，否则留空。不要自行换算数值。
"""


def interpret(ev, dto, route):
    text = ev["text"]
    key = ev.get("key")
    question = ev.get("reply_to","")
    subject = dto.get("subject")
    if isinstance(subject,str) and 1 < len(subject.strip()) <= 64 and subject.strip() in question:
        route["subject"] = subject.strip()
    if ev.get("material_ids") or ev.get("uncertain_time") or route["simulation"]:
        return route
    facts = {}
    rows = dto.get("conditions")
    for item in rows[:8] if isinstance(rows,list) else []:
        if not isinstance(item,dict):continue
        domain, quote = item.get("domain"), item.get("quote")
        if domain not in ("preparation","eligibility","history","scenario"):continue
        if not isinstance(quote,str) or not quote.strip() or quote not in text:continue
        facts.setdefault(domain,[]).append(quote.strip())
    # A short answer inherits the question's unit and subject. Only an
    # explicit, independent availability clause can also update study time.
    job = bool(facts.get("eligibility")) or key=="constraints" or (
        route["kind"] in ("eligibility","time","question") and
        bool(re.search("到岗|实习期|出勤|连续实习|开始实习|入职",question or text)))
    parts = facts.get("preparation",[])
    if job and not parts:
        parts = [x for x in re.split("[，,。；;]",text) if re.search("准备|学习|备考|练习|做项目",x)]
    if job:
        parts = [x for x in parts if re.search("准备|学习|备考|练习|做项目|每周.{0,6}小时",x)]
    fragments = "，".join(parts)
    valid = budget(fragments)["confirmed"]
    if facts:route["conditions"]=facts
    if job and (dto or key or route["kind"]=="time") and route["kind"] in ("eligibility","time","question","ownership") and not re.search("[?？]",text):
        route.update(kind="eligibility",owner=J,intents=["eligibility"],secondary="",
                     mode="semantic",override="岗位条件与准备预算分开记录")
    if job and not valid and route["kind"]=="eligibility":
        route["intents"]=["eligibility"]
    if valid and not re.search("假如|假设|试算|先不改|只是问",text):
        route["budget_text"]=fragments
        if route["kind"] in ("question","time"):
            route.update(kind="time",owner=L,intents=["time"],mode="semantic")
        elif "time" not in route["intents"]:route["intents"].append("time")
    elif job or (facts and not parts):
        route["intents"]=[k for k in route["intents"] if k!="time"]
        if route["kind"]=="time":
            route.update(kind="question",owner=dto.get("owner") or L,intents=["question"],mode="semantic")
        route["budget_text"]=""
    route["changed"]=(route["kind"],route["owner"])!=(ev["kind"],ev["owner"])
    return route
