"""Compile a narrowly scoped follow-up into enforced domain and evidence limits."""
import re
from datetime import date

# Explicitly separate employer recruitment sites from aggregators (including 国聘).
EMPLOYERS = (
    "talent.alibaba.com", "careers.tencent.com", "zhaopin.meituan.com",
    "jobs.bytedance.com", "jobs.bilibili.com", "job.chinatelecom.com.cn",
    "zhaopin.chnenergy.com.cn", "career.honor.com", "maker.haier.net",
)
SOURCE_GROUPS = {"company_official": "企业招聘官网", "enterprise_disclosure": "企业披露",
                 "official_statistics": "统计原表"}
FIELD_PATTERNS = {
    "岗位名称": r"岗位名称|职位名称",
    "投递状态": r"正在招聘|招聘中|在招|开放申请|接受投递|正在接受申请|立即投递|申请职位|投递截止|报名截止|已截止|已下线|停止招聘",
    "到岗天数": r"(?:[一二三四五六七1-7]\s*天\s*[/／每]\s*周|(?:每周|一周).{0,8}[一二三四五六七1-7]\s*天)",
    "Python要求": r"(?i)(?:掌握|熟悉|要求|熟练|会用|至少|使用|不限).{0,36}Python|Python.{0,22}(?:优先|加分|必需|必须|熟练|掌握|任选|至少)",
    "SQL要求": r"(?i)(?:掌握|要求|使用|熟悉|熟练|至少).{0,36}SQL|SQL.{0,22}(?:优先|加分|必需|必须|熟练|掌握|任选|至少)",
    "更新时间": r"(?:更新|发布|刷新).{0,6}20\d{2}",
    "实际部署": r"已上线|已部署|已落地|投入使用|正式上线|已投用|开始使用",
}


def intersection(first, second):
    """Use the more specific host. Empty intersections must never become defaults."""
    return list(dict.fromkeys(a if a == b or a.endswith("." + b) else b
                              for a in first for b in second
                              if a == b or a.endswith("." + b) or b.endswith("." + a)))


def restrictions(role, task, dispatch, custom, groups, parse):
    d = dispatch or {}
    spec = d.get("search_constraints", d)
    if not isinstance(spec, dict):
        raise ValueError("检索约束格式错误")
    target = spec.get("source_type")
    fields = spec.get("required_fields", [])
    if not isinstance(fields, list) or any(not isinstance(x, str) or x not in FIELD_PATTERNS for x in fields):
        raise ValueError("检索必需字段不受支持")
    fields = list(dict.fromkeys(fields))
    jobs = role == "职业匹配"
    if jobs and re.search("官网|官方招聘|企业招聘站", task) and not re.search(
            "不限于?官网|不只.{0,5}官网|官网或|官网和.{0,8}平台|不用.{0,4}官网", task):
        target = "company_official"
    if not jobs and re.search("仅查企业披露|只查企业年报|只看企业公告", task):
        target = "enterprise_disclosure"
    if not jobs and re.search("只查官方统计|仅查统计原表", task):
        target = "official_statistics"
    if target is not None and (not isinstance(target, str) or target not in SOURCE_GROUPS or
                   jobs != (target == "company_official")):
        raise ValueError("角色与指定来源类型不匹配")
    if jobs and (target or d.get("op") == "verify_job_evidence" or d.get("intent") == "verify_job_evidence"):
        for field, key in (("投递状态", "在招|可投|投递状态|还招|报名截止"),
                           ("Python要求", "(?i)python"), ("到岗天数", "到岗|每周.{0,5}天")):
            if re.search(key, task) and field not in fields:
                fields.append(field)
    if "allowed_hosts" in spec and not parse(spec["allowed_hosts"]):
        raise ValueError("指定域名范围不能为空")
    if not target and "allowed_hosts" not in spec and not fields:
        return None
    if target == "company_official":
        hosts = intersection(EMPLOYERS, [h for k in ("科技招聘","国企招聘","跨行业招聘") for h in groups[k]])
    elif target:
        hosts = list(groups[SOURCE_GROUPS[target]])
    else:
        hosts = None
    for bounds in ([custom] if custom else []) + ([parse(spec["allowed_hosts"])] if "allowed_hosts" in spec else []):
        hosts = bounds if hosts is None else intersection(hosts, bounds)
    return dict(source_type=target, allowed_hosts=hosts, required_fields=fields)


def constrain(plan, rules):
    if not rules or rules["allowed_hosts"] is None:
        return plan
    allowed = rules["allowed_hosts"]
    if not allowed:
        return []
    final = []
    for i, entry in enumerate(plan):
        if rules["source_type"]:
            # Keep the search engine's site filter short and the same for retries.
            sets = [allowed[k:k+4] for k in range(0, len(allowed), 4)]
            hosts = sets[i % len(sets)]
        else:
            hosts = intersection(entry["hosts"], allowed)
        if hosts:
            final.append(dict(entry, hosts=hosts, group=SOURCE_GROUPS.get(rules["source_type"], entry["group"])))
    return final


def open_status(text):
    if re.search(r"已截止|已下线|已结束|停止招聘|暂停投递|不再接受|已关闭|已招满|已过期|已失效|非招聘中|不在招聘中|未开放申请|不开放申请|暂未招聘|停止投递", text):
        return "closed"
    dates = re.findall(r"(?:截止|截至|有效期至).{0,10}?(20\d\d)[年./-](\d{1,2})[月./-](\d{1,2})", text)
    for parts in dates:
        try:
            if date(*map(int, parts)) < date.today():
                return "closed"
        except ValueError:
            return "unknown"
    return "open" if re.search("正在招聘|招聘中|开放申请|正在接受申请|正在接受投递", text) else "unknown"


def field_audit(pages, findings, trace):
    rules = trace.get("constraints") or {}
    requested = rules.get("required_fields", [])
    if not requested:
        return []
    checks = []
    for page in pages:
        ident = page["id"]
        spans = [f["quote"] for f in findings if f["state"] == "supported" and f["quote"]
                 and ident in f["evidence_refs"]]
        text = "\n".join(spans)
        state = open_status(text)
        if open_status(page["text"]) == "closed":
            state = "closed"
        missing = [k for k in requested if not re.search(FIELD_PATTERNS[k], text)
                   and not (k == "岗位名称" and page.get("title") and spans)]
        if "投递状态" in requested and state != "open" and "投递状态" not in missing:
            missing.append("投递状态")
        checks.append(dict(id=ident, status=state, missing=missing))
    trace["field_checks"] = checks
    if not any(not row["missing"] for row in checks):
        return ["没有单一来源同时核实所需字段（"+"、".join(requested)+"），仅保留可追溯的单项事实。"]
    return []
