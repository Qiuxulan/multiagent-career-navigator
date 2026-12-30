"""Read-only GitHub history for a user-supplied public repository, pinned to its indexed HEAD."""

from pathlib import Path
from urllib.parse import quote, urlencode
import hashlib, json, re
from .remote import fetch_public
from ..cancellation import check_stop, RunStopped


def api(route):
    raw, _, _ = fetch_public("https://api.github.com/repos/" + route, 5_000_000)
    return json.loads(raw)


def candidates(paths, query):
    named = set(re.findall(r"[A-Za-z0-9_.-]+\.(?:py|ts|js|java|go|sql|cpp)", query))
    terms = set(re.findall(r"[a-z]{4,}", query.lower())) - {
        "github",
        "commit",
        "file",
        "https",
        "author",
        "repo",
    }
    scoring = [
        (
            r"召回|找回|精排|推荐|排序",
            r"recommender|recommend|recall|ranking|ranker|retriev",
        ),
        (
            r"调参|精排|排序|校准",
            r"tune.*(?:rank|weight)|calibrate.*rank|rerank|ltr_rank|rank\.",
        ),
        (r"智能体|工具调用|路由", r"agent|tool|routing"),
        (r"RAG|检索", r"retriev|rag|rerank|embed"),
        (r"评估|评测", r"eval|metric"),
    ]

    def score(p):
        name = p.rsplit("/", 1)[-1].lower()
        matches = sum(
            3
            for q, pattern in scoring
            if re.search(q, query, re.I) and re.search(pattern, name)
        )
        if re.search("召回|找回|推荐|精排", query) and re.search(
            r"^recommender\.", name
        ):
            matches += 6
        if re.search("调参|精排|排序", query) and re.search(r"tune.*rank", name):
            matches += 6
        return 20 * (name in named) + matches + sum(2 for v in terms if v in name)

    files = [
        p
        for p in paths
        if re.search(r"\.(py|js|ts|java|go|cpp|sql|rs|tsx|ipynb)$", p, re.I)
        and not re.search(
            r"(^|/)(test|vendor|node_modules|\.git)|secret|token|credential|password",
            p,
            re.I,
        )
    ]
    return sorted(
        (p for p in files if score(p) > 0), key=lambda p: (-score(p), len(p), p)
    )[:3]


def git_reader(cache, item, rev, base, paths):
    """Git reads only a bare repo and the named paths. Never check out a working tree."""
    import os, subprocess
    from urllib.parse import parse_qs

    if not re.fullmatch("M[0-9a-f]+", item["id"]):
        raise ValueError("资料编号无效")
    directory = Path(cache) / "remote" / item["id"] / "commits.git"
    url = "https://github.com/" + base.removesuffix("/commits") + ".git"

    def run(args):
        check_stop()
        return subprocess.run(
            ["git", "-c", "core.hooksPath=NUL", *args],
            timeout=60,
            check=True,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env={
                **os.environ,
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_LITERAL_PATHSPECS": "1",
                "GIT_ALLOW_PROTOCOL": "https",
            },
        ).stdout

    def git(*args):
        return run(["--git-dir=" + str(directory), *args])

    if not directory.exists():
        directory.parent.mkdir(parents=True, exist_ok=True)
        run(
            [
                "clone",
                "--bare",
                "--single-branch",
                "--no-tags",
                "--filter=blob:none",
                url,
                str(directory),
            ]
        )
    if git("config", "--get", "remote.origin.url").strip() != url:
        raise ValueError("仓库缓存来源不符")
    try:
        git("rev-parse", "--verify", rev + "^{commit}")
    except subprocess.CalledProcessError:
        git("fetch", "--no-tags", "origin", rev)
    accounts = {}
    try:
        for row in api(base + "?sha=" + rev + "&per_page=100"):
            accounts[row["sha"]] = row.get("author") or {}
    except RunStopped:
        raise
    except Exception:
        pass

    def read(route):
        if "?" in route:
            name = parse_qs(route.split("?", 1)[1])["path"][0]
            return [
                dict(sha=h)
                for h in git(
                    "log", "--no-merges", "--format=%H", "-30", rev, "--", name
                ).splitlines()
            ]
        sha = route.rsplit("/", 1)[1]
        files = []
        changes = git(
            "show",
            "--format=",
            "--numstat",
            "--no-renames",
            "--no-ext-diff",
            "--no-textconv",
            sha,
            "--",
            *paths,
        )
        for line in changes.splitlines():
            add, remove, filename = line.split("\t", 2)
            if filename not in paths or not add.isdigit():
                continue
            patch = git(
                "show",
                "--format=",
                "--no-renames",
                "--no-ext-diff",
                "--no-textconv",
                sha,
                "--",
                filename,
            )
            files.append(
                dict(
                    filename=filename,
                    status="modified",
                    additions=int(add),
                    deletions=int(remove),
                    patch=patch,
                )
            )
        return dict(
            sha=sha,
            files=files,
            commit=dict(
                author=dict(date=git("show", "-s", "--format=%aI", sha).strip())
            ),
            author=accounts.get(sha, {}),
        )

    return read


def history(item, paths, query, cache, fetch=api):
    meta = item["metadata"]
    owner = meta["owner"]
    repo = meta["repo"]
    rev = meta["revision"]
    if not all(
        re.fullmatch(r"[\w.-]{1,100}", x) and x not in (".", "..")
        for x in (owner, repo)
    ) or not re.fullmatch(r"[a-fA-F0-9]{40,64}", rev):
        raise ValueError("仓库标识无效")
    base = f"{quote(owner)}/{quote(repo)}/commits"
    paths = candidates(paths, query)
    key = hashlib.sha256(json.dumps([base, rev, paths, "v4"]).encode()).hexdigest()
    out = Path(cache) / ("history_" + key + ".json")
    if out.exists():
        return json.loads(out.read_text("utf8"))
    result = dict(
        version=rev,
        paths=paths,
        records=[],
        errors=[],
        material_id=item["id"],
        scope="仅核对所列文件，每个文件最多八条非合并提交。未匹配不代表没有贡献。",
    )
    if (
        fetch is api
        and paths
        and (Path(cache) / "remote" / item["id"] / "commits.git").exists()
    ):
        try:
            fetch = git_reader(cache, item, rev, base, paths)
        except RunStopped:
            raise
        except Exception:
            pass
    details = {}
    for path in paths:
        check_stop()
        try:
            rows = fetch(base + "?" + urlencode(dict(path=path, sha=rev, per_page=30)))
            if not isinstance(rows, list):
                raise ValueError()
            picked = 0
            for row in rows:
                sha = row.get("sha", "")
                if (
                    not re.fullmatch("[0-9a-f]{40,64}", sha)
                    or len(row.get("parents", [])) > 1
                ):
                    continue
                if picked == 8:
                    break
                if sha not in details:
                    details[sha] = fetch(base + "/" + sha)
                data = details[sha]
                if data.get("sha") != sha or len(data.get("parents", [])) > 1:
                    continue
                f = next(
                    (v for v in data.get("files", []) if v["filename"] == path), None
                )
                if (
                    not f
                    or f.get("status") not in ("modified", "added", "renamed")
                    or not f.get("additions")
                ):
                    continue
                # Never cache raw patches, email addresses or commit messages.
                inserted = "\n".join(
                    x[1:]
                    for x in f.get("patch", "").splitlines()
                    if x.startswith("+")
                    and not x.startswith("+++")
                    and not x[1:].lstrip().startswith(("#", "//"))
                )
                symbols = [
                    s
                    for s in re.findall(
                        r"(?m)^\s*(?:async\s+)?(?:def|class|function)\s+([a-zA-Z_]\w*)",
                        inserted,
                    )
                    if re.search(
                        "tune|score|candidate|rank|recall|recommend|search|eval|predict|fit|weight|retriev",
                        s,
                        re.I,
                    )
                ][:6]
                tags = [
                    label
                    for label, pattern in [
                        ("召回", r"recall|retrieve|candidate|<=>"),
                        ("排序", r"rerank|rank_|ranking|score|sort\("),
                        (
                            "调参/评测",
                            r"tuning|random_search|ndcg|parameter_grid|grid_search|trial",
                        ),
                    ]
                    if re.search(pattern, inserted, re.I)
                ]
                login = (data.get("author") or {}).get("login", "")
                if not re.fullmatch(r"[a-zA-Z0-9_-]{1,70}", login):
                    login = ""
                result["records"].append(
                    dict(
                        sha=sha,
                        path=path,
                        account=login,
                        date=data["commit"]["author"]["date"][:10],
                        additions=f["additions"],
                        deletions=f["deletions"],
                        symbols=symbols,
                        tags=tags,
                        url=f"https://github.com/{owner}/{repo}/commit/{sha}",
                    )
                )
                picked += 1
        except RunStopped:
            raise
        except Exception as exc:
            result["errors"].append(dict(path=path, reason=type(exc).__name__))
    if result["errors"] and fetch is api and paths and not result["records"]:
        try:
            return history(
                item, paths, query, cache, git_reader(cache, item, rev, base, paths)
            )
        except RunStopped:
            raise
        except Exception:
            pass
    if not result["errors"] and result["records"]:
        out.write_text(json.dumps(result, ensure_ascii=False), "utf8")
    return result


def declared_account(text):
    # Never infer identity from a URL, a teammate, a question, or a hypothetical.
    if re.search("假如|如果|若|吗|[？?]|不确定|可能|不是",text):
        return ""
    m = re.search(r"(?:我|本人|用户)(?:自述|确认|提供)?的?\s*github\s*(?:账号|用户名|账户|ID)\s*(?:是|为|[：:])\s*@?([a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?)(?![a-z0-9_-])",text,re.I)
    return m[1] if m else ""


def examine(personal, task):
    from ..agents import Reply

    personal.prepare()
    wanted = task.get("material_ids", [])
    rows = []
    findings = []
    sources = []
    logs = []
    gaps = []
    for material, index in personal.index.entries if personal.index else []:
        if wanted and material["id"] not in wanted:
            continue
        if not re.match(r"https?://(?:www\.)?github\.com/", material["location"], re.I):
            continue
        if not index or material.get("metadata", {}).get("kind") != "github":
            gaps.append("仓库未成功读取，无法核验提交。")
            continue
        prior = task.get("prior_paths",{}).get(material["id"],[])
        query = task["question"]
        if prior and declared_account(query):
            query += " " + " ".join(p.split("/")[-1] for p in prior)
        result = history(
            material, list(index.catalog), query, personal.index.base
        )
        logs.append(result)
        if result["errors"]:
            gaps.append("部分提交记录无法读取，保留已核对的内容。")
        for rec in result["records"]:
            ref = task["id"] + "S" + str(len(sources) + 1)
            name = rec["account"] or "未关联账号"
            # Public author handle lives in local audit metadata. Only pseudonymous tags are sent to the advisors.
            label = (
                "账号" + hashlib.sha256(name.lower().encode()).hexdigest()[:6]
                if rec["account"]
                else name
            )
            match = bool(
                rec["account"]
                and any(
                    v.strip("@").casefold() == name.casefold()
                    for v in [declared_account(task["question"]),*re.split(r"[\s,，、;；]+", personal.names)]
                )
            )
            hint = "匹配用户自报的账号，身份未独立验证" if match else "账号与用户关系待核"
            text = f"{rec['date']} {rec['sha'][:10]} {label} 改动 {rec['path']}，+{rec['additions']} / -{rec['deletions']}。"
            text += (
                "新增行匹配"
                + ("、".join(rec["tags"]) or "未识别具体算法")
                + "。"
                + ("涉及 " + ", ".join(rec["symbols"]) + "。" if rec["symbols"] else "")
            )
            rec.update(ref=ref, alias=label, declared_match=match)
            obs = text + hint + "，单次提交不能证明整个模块由个人独立完成。"
            rows.append(obs)
            sources.append(
                dict(
                    id=ref,
                    kind="github_commit",
                    material_id=material["id"],
                    title="GitHub 提交 " + rec["sha"][:10],
                    url=rec["url"],
                    text=text,
                    revision=rec["sha"],
                    path=rec["path"],
                )
            )
            findings.append(
                dict(
                    statement=obs,
                    evidence_refs=[ref],
                    state="supported",
                    quote=text,
                    provenance="提交记录",
                )
            )
    if not rows:
        gaps.append("未取得与任务匹配的文件提交，原个人贡献保持待核验。")
    elif not any(v["declared_match"] for l in logs for v in l["records"]):
        gaps.append("提交账号与本人关系尚未确认，不能据此认定独立贡献。")
    note = (
        "已核对新增仓库的文件级历史，发现" + str(len(rows)) + "条提交与文件的对应记录。"
        if rows
        else "GitHub 核验未得到可采用的提交记录。"
    )
    a = dict(
        status="done",
        findings=findings,
        brief=note + "".join(gaps),
        sources=sources,
        unresolved=gaps,
        github=logs,
        changes=[note],
        changes_fit=bool(rows),
    )
    if rows and not any(v["declared_match"] for l in logs for v in l["records"]):
        a["clarify"] = dict(
            question="仓库提交中哪个 GitHub 账号属于你？可在资料与署名中登记公开账号，无需提供邮箱。",
            reason="只把匹配的文件改动记为个人贡献线索。",
        )
    return Reply(
        answer="\n".join([note, *rows, *gaps]),
        artifact=a,
        personal=dict(
            sources=[],
            claims=[],
            gaps=gaps,
            resources=personal.overview["materials"],
            trace=dict(
                phase="github", local_hits=len(rows), new=[s["id"] for s in sources]
            ),
        ),
    )
