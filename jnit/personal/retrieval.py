"""Focused personal retrieval. Work only inside the user's attached, indexed scope."""

import re
from collections import Counter, defaultdict
from itertools import zip_longest
from pathlib import PurePosixPath

from ..cancellation import check_stop
from .context import deep_windows, overlaps, select, window
from .index import tokens
from .privacy import public_candidate


def baseline(index, queries, limits, names, overview=False, supplemental=False):
    rankings = [
        index.search(
            q,
            limit=limits.extra_hits if i or supplemental else limits.search_hits,
            focused=True,
        )
        for i, q in enumerate(queries)
    ]
    if overview and not supplemental:
        rankings.insert(0, index.panorama())
    if not index.focus_paths and (
        (overview and not supplemental)
        or re.search(r"论文|作者|署名|paper|author", queries[0], re.IGNORECASE)
    ):
        rankings.insert(1, index.author_candidates())
    hits = (row for group in zip_longest(*rankings) for row in group if row)
    if overview and index.reference_count:
        hits = sorted(hits, key=lambda s: bool(s.get("reference_only")))
    return select(
        (s for s in hits if public_candidate(s)), queries, limits, overview, names
    )


def diversify_overview(index, queries, seeds, limits, names, trace):
    """Reserve excerpts from matching project roots inside the same eight-window budget."""
    if not hasattr(index,"entries") or index.focus_paths or limits.source_limit<2:
        return seeds
    question=queries[0]
    families=[
        (r"推荐|搜推|排序|召回", r"推荐|recommen|rank|retriev", "评估 分工 NDCG 召回 排序 推荐"),
        (r"大模型|智能体|agent|rag|检索增强",r"rag|智能体|知识库|agent|大模型","RAG 检索 retrieve rerank embed ingestion function calling 评测"),
        (r"数据分析|数据工程|可视化|数据处理",r"数据|data|sql|可视化","SQL 统计 分析 清洗 数据 评估")]
    matches=[]
    for topic,pattern,keyword in families:
        if not re.search(topic,question,re.I):continue
        pool=[]
        for resource,idx in index.entries:
            if not idx:continue
            paths=[p for p,meta in idx.catalog.items() if not meta.get("failed") and not meta.get("reference_only")
                   and public_candidate(meta) and re.search(pattern,p.split("/")[0],re.I)]
            if not paths:continue
            for hit in idx.search(keyword,limit=18,expand=False,paths=paths):
                item=index.annotate(hit,resource)
                if public_candidate(item) and not item.get("reference_only"):
                    pool.append(item)
        preferred=[]
        for pattern2 in (r"分工|答辩|评估|评测|实验|readme|报告|设计",r"\.(py|js|ts|ipynb|sql|java)$"):
            row=next((x for x in pool if re.search(pattern2,x["path"],re.I) and x not in preferred),None)
            if row:preferred.append(row)
        if pool:matches.append((preferred+[x for x in pool if x not in preferred])[:2])
    if not matches:return seeds
    picks=[item for row in zip_longest(*matches) for item in row if item]
    selected=select(picks+seeds,queries,limits,True,names)
    trace["overview_groups"]=len({tuple(p["path"].split("/")[:2]) for p in selected})
    trace["direction_hits"]=len(matches)
    return selected


def first_pass(index, queries, limits, names, overview, mode, trace, *, balanced=True):
    if mode not in ("R1", "R2", "R3"):
        raise ValueError("个人检索方案须为 R1、R2 或 R3")
    seeds = baseline(index, queries, limits, names, overview)
    trace.update(retrieval_mode=mode, seed_files=len({s["path"] for s in seeds}))
    if overview:
        return diversify_overview(index,queries,seeds,limits,names,trace) if balanced and mode=="R3" else seeds
    typed = re.search(
        r"能力|技能|项目|代码|实现|测试|贡献|分工|评估|验证|报告|调参|实验|自述|负责|设计|模型|课程|开发|调用|记录",
        queries[0],
    )
    exact = re.search(
        r"论文|作者|署名|简历|paper|author|履历", queries[0], re.IGNORECASE
    )
    if (
        not index.focus_paths
        and not exact
        and (mode == "R2" or (mode == "R3" and typed))
    ):
        ranked = related(index, queries, seeds, limits, mode, trace, balanced)
        if ranked:
            return ranked
    windows = [
        s for s in deep_windows(index, seeds, queries, limits) if public_candidate(s)
    ]
    if not windows:
        return seeds
    rest = [s for s in seeds if not any(overlaps(s, p) for p in windows[:2])]
    return select(windows[:2] + rest + windows[2:], queries, limits, False, names)


STOP = set(
    tokens(
        "项目资料 本人个人 能力 实验 结果 分析 查找 找出 材料 说明 哪些 如何 有没有 实际 使用 课程 以及 什么 实现"
    )
)
OWNER = re.compile(
    r"我(?:主要)?(?:负责|设计|实现|独立|对此|主导|参与|承担)|由我|本人(?:负责|完成|设计)|个人贡献|人工参与|责任归属"
)
TEAM = re.compile(r"队友|组员|团队分工|待认领|分工|负责人")
REPORT = re.compile(
    r"评估|测试|实验|验证|消融|准确率|结果|指标|对照|report|evaluat|eval|metric|test|benchmark",
    re.IGNORECASE,
)
IMPLEMENT = re.compile(
    r"实现|管线|开发|编排|接口|调用|函数|代码|训练|模型|算法|pipeline|code",
    re.IGNORECASE,
)
PARAM = re.compile(r"调参|网格|超参|参数搜索|grid|csv|sweep", re.IGNORECASE)
TEST = re.compile(r"测试|单测|检查|验证|test|check", re.IGNORECASE)
MARKER = re.compile(
    r"(?:lab|exp|hw|assignment|project|实验|作业|课题)[_ -]?[一二三四五六七八九十\d]+",
    re.IGNORECASE,
)
CODE = {
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".py",
    ".cpp",
    ".java",
    ".sql",
    ".go",
    ".ipynb",
    ".rs",
    ".c",
}
AUX = re.compile(
    r"模版|模板|口播|宣讲|答辩|路演|操作手册|任务书|课件|说明书|pptx|readme|prompt|宣传|大纲|计划书",
    re.IGNORECASE,
)


def roles(path):
    name = PurePosixPath(path).name.lower()
    suffix = PurePosixPath(name).suffix
    if suffix == ".csv":
        return "table"
    if suffix in CODE:
        return "test" if re.search(r"test|check|spec[.]", name) else "code"
    if re.search("分工|贡献|交接|日志|usage-log|submission-log|口播|答辩", name):
        return "ownership"
    if re.search(r"报告|report|验证|结果|评估|eval|benchmark|results", name):
        return "report"
    return "context"


def branch(path):
    # Tight boundary for course labs, otherwise prefer the immediate enclosing directory.
    parts = path.split("/")
    for pos, part in enumerate(parts[1:-1], 1):
        if MARKER.fullmatch(part):
            return "/".join(parts[: pos + 1]) + "/"
    stop = len(parts) - 1
    if stop > 2 and parts[stop - 1].lower() in (
        "src",
        "code",
        "tests",
        "reports",
        "docs",
        "results",
        "实验报告",
        "报告",
        "代码",
    ):
        stop -= 1
    return "/".join(parts[:stop]) + "/"


def related(index, queries, seeds, limits, mode, trace, balanced):
    """One-hop directory joins for R2. R3 also searches for missing kinds of evidence across the index."""
    text = " ".join(queries)
    terms = set(tokens(text)) - STOP
    if not terms or not index.files:
        return []
    by_id = {r["id"]: (r, idx) for r, idx in index.entries if idx}
    skill = mode == "R3"
    balanced = balanced and skill
    aliases = anchor_words(text) if balanced else set()
    attribution = bool(
        re.search(
            "个人贡献|分工|归属|谁|本人|我负责|我的|个人设计|人工参与|独立完成|我设计",
            text,
        )
    )
    want = set()
    if IMPLEMENT.search(text):
        want.add("code")
    if REPORT.search(text):
        want.add("report")
    if TEST.search(text):
        want.add("test")
    if PARAM.search(text):
        want.add("table")
    if attribution:
        want.add("ownership")
    folders = {branch(s["path"]) for s in seeds}
    seed_names = {s["path"] for s in seeds}
    ranks = {}
    if skill:
        for q in queries:
            for j, hit in enumerate(index.search(q, limit=28, focused=True)):
                if public_candidate(hit) and not hit.get("reference_only"):
                    ranks.setdefault(hit["path"], 1 / (1 + j / 4))
    # Directory names are context, not proof of capability. Never leave the collection.
    candidates = []
    # Prefer a named project/course over accidental terminology shared with another project.
    asked = (
        set(tokens(queries[0]))
        - STOP
        - {
            "智能",
            "推荐",
            "算法",
            "系统",
            "功能",
            "工程",
            "学习",
            "数据",
            "开发",
            "技术",
        }
    )

    def root_name(path):
        return path.split("/")[1] if path.count("/") >= 2 else ""

    roots = {root_name(f["path"]) for f in index.files}
    matches = {p: len(asked & set(tokens(p))) for p in roots}
    strongest = max(matches.values(), default=0)
    named = (
        {p for p in roots if strongest and matches[p] == strongest} if skill else set()
    )
    for f in index.files:
        path = f["path"]
        if f.get("failed") or f.get("reference_only") or not public_candidate(f):
            continue
        local = any(path.startswith(prefix) for prefix in folders)
        if not local and not skill:
            continue
        p = PurePosixPath(path)
        base = p.name
        name_words = set(tokens(base)) - {"py", "md", "pdf", "docx", "csv"}
        parent_words = set(tokens(str(p.parent)))
        direct = len(name_words & terms)
        group = len(parent_words & terms)
        role = roles(path)
        if named and root_name(path) not in named:
            continue
        if not (local or direct or group or path in ranks):
            continue
        hint = len(set(tokens(f.get("excerpt", "")[:500])) & terms)
        weight = (
            2 * direct
            + min(6, group * 2)
            + hint * 0.65
            + 2 * local
            + 2 * ranks.get(path, 0)
        )
        if path in seed_names:
            weight += 2
        if role in ("report", "code", "table", "test", "ownership"):
            weight += 1
        if balanced:
            names = set(tokens(PurePosixPath(base).stem))
            weight += 4 * bool(names & aliases)
            if role in ("code", "test") and re.search(
                "^__init__|^setup|^conftest", base
            ):
                weight -= 14
        if skill:
            weight += 2 * (role in want) + 4 * (attribution and role == "ownership")
            if role == "table" and "table" in want:
                weight += 2
            if not attribution and AUX.search(base):
                weight -= 3
        candidates.append((weight, f, role))
    candidates.sort(key=lambda row: (-row[0], row[1]["path"]))
    # On a cold index parse only a small selection of companions. Use the same byte and file limits.
    new = [f for _, f, _ in candidates if not f["revision"]]
    remaining = max(0, limits.deep_files - len(trace.get("opened", ())))
    if new and remaining:
        trace.setdefault("opened", []).extend(index.open_related(new[:remaining]))
    by_role = Counter()
    batch = defaultdict(list)
    for weight, f, role in candidates:
        if not f["revision"] or by_role[role] >= 18:
            continue
        batch[f["material_id"]].append((weight, f, role))
        by_role[role] += 1
    pool = []
    for mid, group in batch.items():
        resource, idx = by_id[mid]
        paths = {f["relative_path"]: (weight, role) for weight, f, role in group}
        for row in idx.candidate_passages(paths):
            check_stop()
            weight, role = paths[row["path"]]
            row = index.annotate(row, resource)
            if not public_candidate(row):
                continue
            body = row["text"]
            matched = terms & set(tokens(body))
            score = weight * 0.65 + min(12, len(matched))
            cues = []
            if skill:
                if attribution:
                    claim = OWNER.search(body)
                    team = TEAM.search(body)
                    score += 8 * bool(claim) + 3 * bool(team)
                    cues = [m.group().lower() for m in (claim, team) if m]
                elif role in ("code", "test"):
                    score += 2 * bool(
                        re.search(
                            r"(?m)^\s*(?:async )?(?:def|class|function|public|const) ",
                            body,
                        )
                    )
                    score -= 3 * bool(
                        re.search(r"__init__|conftest|setup[.]", row["path"])
                    )
                elif role == "report":
                    score += min(3, len(re.findall(r"\d+\.\d+|[0-9]+%", body)))
                    score += 2 * bool(
                        re.search(
                            r"测试集|主结果|实验结果|实际结果|验证结果|通过率|test set",
                            body,
                            re.IGNORECASE,
                        )
                    )
                elif role == "table":
                    score += 4 * (row["start"] == 1 and "table" in want)
                if not attribution and AUX.search(PurePosixPath(row["path"]).name):
                    score -= 3
            if balanced:
                score += variety_score(row["path"], role, body, terms, aliases)
                if attribution and re.search(
                    r"我(?:主要)?(?:负责|设计|实现|独立|对此|主导|参与|承担)|本人承担",
                    body,
                ):
                    score += 4
            if score <= 0:
                continue
            crop = window(row, cues + sorted(matched), min(limits.focused_chars, 1050))
            # Crop around an explicit attribution instead of a whole chapter of team work.
            if cues and attribution:
                crop = window(row, cues[:1], min(limits.focused_chars, 1050))
            crop = dict(crop, id=crop["id"] + "-" + mid)
            pool.append((score, crop, role, matched))
    trace.update(
        companion_candidates=len({p[1]["path"] for p in pool}),
        evidence_roles=sorted(want) if skill else [],
    )
    if balanced:
        return diverse(pool, queries[0], attribution, limits, trace)
    chosen, used, covered, seen = [], Counter(), set(), set()
    budget = min(limits.focused_chars, limits.evidence_chars)
    while pool and len(chosen) < min(4, limits.source_limit) and budget > 0:

        def utility(item):
            base, _s, role, hit = item
            bonus = 0
            if skill:
                bonus = 4 * (role in want and not used[role]) + 0.55 * len(
                    hit - covered
                )
                if role in ("table", "test") and role in want and used[role] == 1:
                    bonus += 1
            return base + bonus

        best = max(range(len(pool)), key=lambda i: utility(pool[i]))
        _, s, role, hit = pool.pop(best)
        if s["path"] in seen or any(s["text"] == c["text"] for c in chosen):
            continue
        if not s["text"].strip():
            continue
        if len(s["text"]) > budget:
            s = window(s, sorted(hit), budget)
        chosen.append(s)
        seen.add(s["path"])
        used[role] += 1
        covered.update(hit)
        budget -= len(s["text"])
    trace["selected_roles"] = dict(used)
    return chosen


# Evidence requests depend on the user task, not filenames or benchmark labels.
VOCAB = (
    (r"编排|管线|工作流|工具调用|智能体", "pipeline workflow agent tool server"),
    (r"混合检索|融合|检索增强", "hybrid fusion rrf retrieval"),
    (r"召回|精排|排序|重排", "recall rank rerank"),
    (r"评估|评测|对照", "evaluate evaluation eval benchmark"),
    (r"验证|测试|工作流", "test check e2e"),
    (r"调参|网格|超参", "params sweep grid tuning"),
    (r"分工|协作|自述|贡献", "ownership contribution usage log"),
)


def task_slots(task, attribution):
    """Reserve evidence by requested action, not by amount of matching prose."""
    if attribution:
        return (
            ["author", "division", "author"]
            if TEAM.search(task)
            else ["author", "author"]
        )
    slots = []
    if re.search(r"实现|开发|工作流|调用|源码|复现|编排|函数|模型|代码", task):
        slots.append("code")
    if re.search(r"测试(?!集|结果|指标|分数)|单测|用例|测试脚本", task):
        slots.append("test")
    if re.search(
        r"主结果|实验结果|测试结果|评估结果|验证结果|实测|对照|指标|报告", task
    ):
        slots.append("report")
    if PARAM.search(task):
        slots.append("table")
        if re.search(r"多[个种]|两个|两种|不同模型|各模型|分别", task):
            slots.append("table")
    if re.search(r"评估代码|评测代码|评估脚本|评测脚本", task):
        slots.append("evaluator")
    if "test" in slots and re.search(r"对照|多场景", task):
        slots.append("report")
    elif "code" in slots and "table" not in slots:
        slots.append("code")
    return slots


def anchor_words(query):
    return set().union(
        *(set(words.split()) for pattern, words in VOCAB if re.search(pattern, query))
    )


def variety_score(path, role, body, asked, aliases):
    name = PurePosixPath(path).name.lower()
    stem = set(tokens(PurePosixPath(name).stem))
    if role in ("code", "test"):
        if name.startswith(("__init__.", "conftest.", "setup.")):
            return -18
        if re.search(
            r"promo|narrat|copy|storyboard|presentation|voice|student-script|review-deck|render-|video|口播|脚本制作",
            name,
        ):
            return -18
        definitions = re.findall(
            r"(?m)^\s*(?:async )?(?:def|class|function|public|const) +(\w+)", body
        )
        api = set(tokens(" ".join(definitions)))
        priority = 5 * bool(stem & aliases) + 4 * bool(api & aliases)
        priority += 3 * len(stem & asked) + 4 * bool(definitions)
        priority += 2 * bool(
            re.search(r"(?m)^\s*(?:return |assert |raise |yield )", body)
        )
        if role == "test":
            priority += 4 * bool(
                re.search(r"assert |expect\(|\.assert|checks\.append", body)
            )
        return priority
    if role == "report":
        metric = bool(
            re.search(
                r"(?:[a-zA-Z]+@?\d*|准确率|召回率|精度|通过率).{0,18}?\d+\.\d+",
                body,
                re.IGNORECASE,
            )
        )
        evaluation = bool(
            re.search(
                r"测试集|实测|评估结果|验证结果|通过率|最终结果|test set",
                body,
                re.IGNORECASE,
            )
        )
        measured = re.search(
            r"(?:@\d+|准确率|召回率|精度|通过率|达到了?)\s*(?:为|达到|[:：=])?\s*\d+\.\d+",
            body,
            re.IGNORECASE,
        )
        return (
            8 * bool(measured)
            + 9 * (metric and evaluation)
            + 4
            * bool(
                re.search(
                    r"主结果|测试集|评估结果|实际结果|实验结果|验证结果|验证报告|消融结果",
                    body,
                )
            )
        )
    if role == "table":
        return 3 * len(stem & asked) + 2 * bool(stem & aliases)
    return 0


def diverse(pool, task, attribution, limits, trace):
    """Use one window per file, suppress equivalent exports, skip unfulfilled slots."""
    slots = task_slots(task, attribution)
    terms = set(tokens(task)) - STOP
    chosen, used, covered, missed, seen_text = [], set(), set(), [], set()
    budget = min(limits.evidence_chars, limits.focused_chars)
    count = min(limits.source_limit, 4)

    def kind(s, role):
        if role == "code" and re.search(
            r"\b(?:eval|evaluate|benchmark|evaluation)\b",
            PurePosixPath(s["path"]).stem.lower().replace("_", " "),
        ):
            return "evaluator"
        if role in ("ownership", "context", "report") and attribution:
            if OWNER.search(s["text"]):
                return "author"
            if TEAM.search(s["text"]):
                return "division"
        return role

    # Attribute only within the supported topic. A generic first-person statement in another
    # assignment cannot identify the developer of the requested work.
    weak = set(
        tokens(
            "人工智能 计算机视觉 实验 验证 测试 确认 设计 任务 如何 个人贡献 分工 说明 数据库 负责 具体 哪些 工作 开发 课程 归属 团队 是否 贡献 自述 参与 个人 我的 区分 日志 辅助 什么 人工 验收 项目 实现 智能 哪个"
        )
    ) | {"ai", "test", "log"}
    specific = terms - weak

    def family(s):
        parts = s["path"].split("/")
        return "/".join(parts[:3]) if len(parts) > 3 else s["path"]

    def supports(s):
        path = s["path"].split("/", 2)[-1]
        body = set(tokens(path + " " + s["text"]))
        return bool(
            (specific & body)
            - {"的设", "体的", "中的", "程中", "这个", "个人", "项目", "系统"}
        )

    # A subject immediately before "项目"/"实验" often names the assignment.
    topics = [
        a.lower()
        for a in re.findall(
            r"([a-zA-Z][\w.+-]*?(?=\s)|[一-龥]{2})\s*(?:项目|实验)", task
        )
        if a.lower() not in weak and a.lower() not in STOP
    ]
    anchor_groups = {
        family(s)
        for _, s, _, _ in pool
        if attribution
        and topics
        and any(
            t in (s["path"].split("/", 2)[-1] + " " + s["text"]).lower() for t in topics
        )
    }
    if not anchor_groups and attribution:
        anchor_groups = {family(s) for _, s, _, _ in pool if supports(s)}

    def candidate(item, slot):
        score, s, role, matched = item
        name = PurePosixPath(s["path"]).name.lower()
        actual = kind(s, role)
        if s["path"] in used or (slot and actual != slot):
            return None
        if re.search(r"模板|模版|要求明细|任务书|待确认|\.pptx\.|\.ppt\.", name):
            return None
        if not s["text"].strip() or not (
            matched or role in ("table", "test", "code") and score >= 8
        ):
            return None
        if role == "table" and (s["start"] != 1 or not PARAM.search(task)):
            return None
        if (
            role == "report"
            and slot
            and not re.search(
                r"\d+\.\d+|[0-9]+%|[0-9]+ 次|通过|完成|成功|失败", s["text"]
            )
        ):
            return None
        if attribution:
            if actual not in ("division", "author") and role != "ownership":
                return None
            if anchor_groups and family(s) not in anchor_groups:
                return None
            if not slot and actual not in ("division", "author"):
                return None
        key = re.sub(r"[\s\W_]+", "", s["text"].lower())
        if key in seen_text:
            return None
        # Treat multiple exports of the same report as a single item, even if filenames differ.
        if role in ("context", "report", "ownership"):
            for old in chosen:
                if roles(old["path"]) not in ("context", "report", "ownership"):
                    continue
                a = re.sub(r"[\s\W_]+", "", old["text"].lower())
                if len(key) > 70 and len(a) > 70 and (key[:65] in a or a[:65] in key):
                    return None
        bonus = 1.5 * len((matched & terms) - covered)
        if not slot and not attribution and role in ("code", "test"):
            bonus += 4
        if attribution and actual == "author":
            bonus += 6
        if attribution and supports(s):
            bonus += 5
        if slot == "division" and re.search("分工|协作|任务分配", name):
            bonus += 10
        if slot == "code" and role == "code" and re.search("eval|benchmark|test", name):
            bonus -= 4
        if not attribution and actual == "ownership":
            bonus -= 8
        return score + bonus, key

    for slot in slots + [None] * count:
        if len(chosen) >= count or budget <= 0:
            break
        options = []
        for item in pool:
            rating = candidate(item, slot)
            if rating:
                options.append((rating, item))
        if not options:
            if slot:
                missed.append(slot)
            continue
        (_, key), (_, s, _role, matched) = max(options, key=lambda pair: pair[0][0])
        if len(s["text"]) > budget:
            s = window(s, sorted(matched), budget)
        chosen.append(s)
        seen_text.add(key)
        used.add(s["path"])
        budget -= len(s["text"])
        covered.update(matched)
    trace.update(
        requested_roles=slots,
        unfilled_roles=missed,
        selected_roles=dict(Counter(kind(s, roles(s["path"])) for s in chosen)),
    )
    return chosen
