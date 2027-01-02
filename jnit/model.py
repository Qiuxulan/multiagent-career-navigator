from .cancellation import check_stop
import json
import os
import re
import time
from pathlib import Path

import requests
from dotenv import dotenv_values


class ServiceUnavailable(RuntimeError):
    """Account-wide errors cannot be solved by changing roles."""


class IncompleteOutput(RuntimeError):
    """Both structured output attempts failed."""


def mask_contacts(s):
    s=re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)|(?<!\d)\d{17}[\dxX](?!\d)", "[号码已隐藏]",s)
    s=re.sub(r"[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[邮箱已隐藏]",s)
    return re.sub(r"(?:sk-|ghp_)[a-zA-Z0-9_-]{18,}", "[密钥已隐藏]",s)


class Model:
    learning_catalog = True
    reasoning_effort = "high"

    def _thinking(self, payload, event, workflow=None):
        """Reserve reasoning space separately from the existing JSON budget."""
        if not payload["model"].lower().startswith("deepseek"):
            return payload
        high = self.reasoning_effort in ("medium", "high") and not event.get("structured_pass") and not (event.get("direct_retry") or event.get("extraction"))
        request = dict(payload, thinking={"type": "enabled" if high else "disabled"})
        event.update(model=payload["model"], reasoning_effort=self.reasoning_effort if high else "disabled")
        if high:
            request.pop("temperature", None)
            request["reasoning_effort"] = self.reasoning_effort
            event["documented_effort"] = "high"
            if "max_tokens" in payload:
                # Long evidence reviews may consume the entire short JSON ceiling in reasoning.
                reserve = {"intent.route": 2048, "research.report": 12288}.get(workflow, 4096)
                if workflow=="path.design" and event.get("outline"):
                    # An outline includes diagnosis, shared baseline and several
                    # alternatives. Avoid a full second generation after cutoff.
                    reserve=8192
                request["max_tokens"] += reserve
                event.update(output_budget=payload["max_tokens"], reasoning_reserve=reserve)
        if "max_tokens" in request:
            event["max_tokens"] = request["max_tokens"]
        return request

    def __init__(self):
        root = Path(__file__).resolve().parents[1]
        config = {**dotenv_values(root / ".env"), **os.environ}
        self.key = config.get("JNIT_LLM_API_KEY")
        self.name = config.get("JNIT_LLM_MODEL") or "deepseek-flash"
        self.url = (config.get("JNIT_LLM_BASE_URL") or "https://api.deepseek.com/v1").rstrip("/")
        self.intent_router = str(config.get("JNIT_INTENT_ROUTER","1")).lower() not in ("0","off","false")
        self.adaptive_reasoning = str(config.get("JNIT_ADAPTIVE_REASONING","1")).lower() not in ("0","off","false")
        self.reasoning_effort = str(config.get("JNIT_REASONING_EFFORT") or "high").strip().lower()
        if self.reasoning_effort not in ("medium", "high", "disabled"):
            self.reasoning_effort = "high"
        self.calls = []
        self.delivery_enabled=True
        self.zhihu_key = config.get("JNIT_ZHIHU_ACCESS_SECRET") or ""
        self.zhihu_enabled = str(config.get("JNIT_ZHIHU_ENABLED","0")).lower() in ("1","true","on")
        self.zhihu_cache = {}
        if not self.key:
            raise ValueError("请在 .env 或环境变量中设置 JNIT_LLM_API_KEY")

    def search(self, query):
        event = {"tool": "deepseek_web_search", "query": query}
        self.calls.append(event)
        start = time.monotonic()
        try:
            check_stop()
            response = requests.post(self.url + "/chat/completions",
                headers={"Authorization": "Bearer " + self.key},
                json=self._thinking({"model": "deepseek-flash",
                      "tools": [{"type": "deepseek_web_search"}, {"type": "deepseek_read_url"}],
                      "messages": [{"role": "system", "content": "围绕公开关键词联网检索。优先给出相关原始来源，不要补写未找到的事实。"},
                                   {"role": "user", "content": "请搜索并概括近期可核查的公开资料：" + query}]}, event),
                timeout=(10, 120))
            event["http_status"] = response.status_code
            response.raise_for_status()
            body = response.json()
            if body.get("error"):
                raise ValueError("联网工具返回错误")
            event["usage"] = body.get("usage", {})
            choice = body["choices"][0]
            if choice.get("finish_reason") != "stop":
                raise ValueError("联网回答未完整结束")
            message = choice["message"]
            rows = []
            calls = []
            for step in message.get("server_tool_calls") or []:
                calls.extend(step.get("calls") or [])
            for call in calls:
                if call.get("status") != "completed":
                    continue
                rows.extend(call.get("sources") or [])
                page = call.get("page") or {}
                if page.get("url"):
                    rows.append(page)
            if not calls:
                raise ValueError("模型没有执行联网检索")
            event["tool_calls"] = len(calls)
            pages = []
            seen = set()
            for row in rows:
                url = row.get("url") or ""
                if not url.startswith(("https://", "http://")) or url in seen:
                    continue
                seen.add(url)
                pages.append(dict(url=url, title=row.get("title") or url,
                                  date=row.get("published_at"), kind="摘要",
                                  text=(row.get("snippet") or "")[:3500]))
            event["urls"] = [page["url"] for page in pages]
            event["results"] = pages
            return pages
        except (requests.RequestException, KeyError, ValueError, TypeError, AttributeError, IndexError) as error:
            event["error_type"] = type(error).__name__
            event["error"] = "search_failed"
            return []
        finally:
            event["seconds"] = round(time.monotonic() - start, 3)

    def search_sites(self, query):
        """Return indexed pages only. Never delegate URL selection to chat tools."""
        check_stop()
        from copy import deepcopy
        key = " ".join(query.split())
        cache = self.__dict__.setdefault("_site_results", {})
        if key in cache:
            self.calls.append(dict(tool="site_cache", query=query, cached=True, seconds=0))
            return deepcopy(cache[key])
        event = {"tool": "site_search", "query": query}
        self.calls.append(event)
        start = time.monotonic()
        try:
            response = requests.post(
                self.url + "/tools/search", headers={"Authorization": "Bearer " + self.key},
                json={"query": query, "count": 20, "need_content": True},
                timeout=(8, 35), allow_redirects=False)
            event["http_status"] = response.status_code
            if response.status_code != 200:
                event["error"] = "HTTP " + str(response.status_code)
                return []
            body = response.json()
            if not isinstance(body, dict) or body.get("error") or not isinstance(body.get("results"), list):
                event["error"] = "invalid_response"
                return []
            event["count"] = len(body["results"])
            if body["results"] and len(cache) < 40:
                cache[key] = deepcopy(body["results"])
            return body["results"]
        except (requests.RequestException, ValueError) as exc:
            event["error"] = type(exc).__name__
            return []
        finally:
            event["seconds"] = round(time.monotonic() - start, 3)

    def ask_research(self, stage, system, data):
        return self._json(system, data, research=stage)

    def ask(self, system, data):
        return self._json(system, data)

    def ask_bounded(self, stage, system, data, smaller):
        return self._json(system, data, workflow=stage, smaller=smaller)

    def ask_personal(self, stage, system, data):
        """Keep structured extraction separate from the other roles' generation settings."""
        return self._json(system, data, stage)

    def _json(self, system, data, stage=None, *, research=None, workflow=None, smaller=None):
        limits = {'plan': 2600, 'profile': 2400, 'review': 1200}
        if stage=="profile" and isinstance(data,dict) and data.get("画像阶段")=="focused":
            limits["profile"]=4200
        payload = dict(model=self.name, temperature=0.2, max_tokens=limits.get(stage, 2000),
                       response_format={"type": "json_object"},
                       messages=[{"role": "system", "content": system},
                                 {"role": "user", "content": json.dumps(data, ensure_ascii=False, separators=(',', ':'))}])
        if research:
            payload.update(temperature=0, max_tokens=1000 if research == 'plan' else 4600)
        if workflow:
            cap = 650 if workflow.startswith(("council.","forum.")) else {"report.compose":5700,"speak.turn":1500,"dialog.check":620,"dispatch.delta":900,"dispatch.reuse":440,"market.jobs":4900,"market.sector":3800,"market.plan":850,"solo.profile":6500,"solo.rewrite":500,"intent.route":480,"intent.domain":260,"learning.start": 3200, "learning.report": 3600, "path.design": 3600,
                   "path.queries":650, "path.resources":1800, "path.review":2200, "team.review":3500,"dialog.public":1350,
                   "peer.inspect":850, "peer.resolve":800, "trial.choose": 380, "trial.tools": 400, "dispatch.choose": 400, "dispatch.replenish": 1600, "dispatch.frontier":2400, "dispatch.reconcile":1850, "dispatch.audit":1200, "discussion.summary":1800,
                   "zhihu.plan":800,"zhihu.select":2000,"market.outlook":1100}[workflow]
            if workflow=="dispatch.delta":
                cap=min(3600,max(600,360*len(data.get("work",[]))))
            if workflow=="report.compose" and len(data.get("目录",[]))>4:
                cap=9000
            payload.update(temperature=0, max_tokens=cap)
        previous = {}
        for attempt in range(2):
            if stage or workflow or research:
                payload["messages"][1]["content"]=mask_contacts(payload["messages"][1]["content"])
            event = {"attempt": attempt + 1}
            if workflow:
                event.update(stage=workflow, max_tokens=payload["max_tokens"],
                             input_chars=sum(len(m["content"]) for m in payload["messages"]))
            if research:
                event.update(stage='research.' + research, max_tokens=payload['max_tokens'])
            if stage:
                event.update(stage='personal.'+stage, max_tokens=payload['max_tokens'],
                             input_chars=sum(len(m['content']) for m in payload['messages']))
            # Only bounded extraction and query construction use the fast first
            # pass. Synthesis, personal attribution and decisions keep the
            # configured effort. An invalid first pass gets the full context.
            if (attempt==0 and getattr(self,"adaptive_reasoning",False)
                    and self.name.lower().startswith("deepseek") and self.reasoning_effort!="disabled"
                    and isinstance(data,dict) and (
                        (research=="plan" and data.get("产出规则") and not data.get("同伴补查"))
                        or (workflow=="path.resources" and data.get("检索结果"))
                        or workflow in ("zhihu.plan","zhihu.select","solo.profile","report.compose","speak.turn","dialog.check","dispatch.reconcile","dispatch.choose","dispatch.frontier","dialog.public","path.review","intent.route")
                        or stage in ("plan","profile","review")
                        or (research=="report" and data.get("仅提取本批原文")))):
                event["structured_pass"]=True
            if workflow=="path.design" and isinstance(data,dict) and data.get("调度指令") and "本次预算" in data:
                event["outline"]=True
            if (attempt and previous.get("finish_reason") == "length" and (research=="report" or workflow in ("dispatch.frontier","dialog.public","path.review") or
                    previous.get("reasoning_tokens") or workflow in ("zhihu.plan","zhihu.select")
                    or (workflow == "path.design" and "调度指令" not in data))):
                event["direct_retry"] = True
            if (attempt and previous.get("retry")=="coverage" and stage == "profile"
                    and getattr(self,"adaptive_reasoning",False)):
                # A quote mismatch needs exact spans, not a second lengthy analysis.
                payload["messages"][0]["content"] += "\n只保留能从当前来源逐字拷贝的短引文。无法定位时舍弃该判断。"
                event["extraction"] = True
            if (getattr(self,"adaptive_reasoning",False) and workflow == "path.design"
                    and "调度指令" not in data and "文件前提" in data):
                # Standalone scheduling uses a fixed schema and local minute accounting.
                event["extraction"] = True
            if getattr(self, "adaptive_reasoning", False) and workflow in (
                    "zhihu.plan", "zhihu.select", "market.plan", "market.jobs",
                    "path.queries", "dispatch.choose", "solo.rewrite"):
                event["extraction"] = True
            if (research=="report" and getattr(self,"adaptive_reasoning",False)
                    and isinstance(data,dict) and data.get("每条判断的product必选其一")):
                # The next validator checks each excerpt against its own page.
                # Do not spend a full reasoning budget to fill an extraction quota.
                event["extraction"]=True
            if workflow in ("speak.turn","dialog.check","report.compose","dispatch.delta","dispatch.reuse","intent.domain") and getattr(self,"adaptive_reasoning",False):
                event["extraction"]=True
            previous = event
            request_body = self._thinking(payload, event, event.get("stage"))
            self.calls.append(event)
            start = time.monotonic()
            try:
                check_stop()
                response = requests.post(self.url + "/chat/completions", json=request_body,
                                         headers={"Authorization": "Bearer " + self.key},
                                         timeout=(4, 30) if workflow=="intent.route" else (10, 55 if workflow in ("speak.turn","dialog.check","report.compose") else 150))
                event["http_status"] = response.status_code
                if not response.ok:
                    if response.status_code in (401, 402, 403, 429):
                        raise ServiceUnavailable("模型服务暂不可用，HTTP " + str(response.status_code))
                    raise RuntimeError("模型请求失败，HTTP " + str(response.status_code))
                try:
                    body = response.json()
                    event["usage"] = body.get("usage") or {}
                    event["response_model"] = body.get("model", self.name)
                    # Usage includes reasoning. Never persist the reasoning text.
                    event["reasoning_tokens"] = (event["usage"].get("completion_tokens_details") or {}).get("reasoning_tokens")
                    choice = body["choices"][0]
                    event["finish_reason"] = choice.get("finish_reason")
                    value = json.loads(choice["message"]["content"])
                    valid = isinstance(value, dict) and choice.get("finish_reason") != "length"
                    if valid and workflow:
                        valid = choice.get("finish_reason") == "stop"
                        if workflow in ("market.jobs","market.sector"):
                            valid = valid and isinstance(value.get("items"),list)
                        if workflow == "solo.profile":
                            valid = valid and all(isinstance(value.get(k),list) and value[k] for k in ("projects","skills","resume","interview"))
                        if workflow == "solo.rewrite":
                            valid = valid and isinstance(value.get("text"), str) and 0 < len(value["text"].strip()) <= 240
                        if workflow == "path.design":
                            valid = valid and isinstance(value.get("routes"), list) and bool(value["routes"])
                        if workflow == "path.resources":
                            valid = valid and isinstance(value.get("resources"), list)
                        if workflow == "path.queries":
                            valid = valid and isinstance(value.get("queries"), list)
                        if workflow in ("path.review","team.review"):
                            valid = valid and isinstance(value.get("answer"),str) and bool(value["answer"].strip())
                        if workflow.startswith("learning."):
                            query = workflow == "learning.start" and (
                                value.get("search_queries") or value.get("search_query"))
                            answer = isinstance(value.get("answer"), str) and value["answer"].strip()
                            structured = "调度指令" not in data or isinstance(value.get("artifact"), dict)
                            valid = valid and bool(query or (answer and structured))
                    if valid and research:
                        key = "queries" if research == "plan" else "artifact"
                        valid = (choice.get('finish_reason') == 'stop'
                                 and isinstance(value.get(key), list if research == 'plan' else dict))
                    if stage:
                        keys = {'plan': ('queries', 'groups'), 'profile': ('claims',), 'review': ('verdicts',)}
                        valid = (valid and choice.get("finish_reason") == "stop"
                                 and any(isinstance(value.get(k), list) for k in keys[stage]))
                    if valid and (event.get("structured_pass") or workflow in ("zhihu.plan", "zhihu.select")):
                        valid=structured_result(value,data,event["stage"])
                        if not valid:event["retry"]="coverage"
                    if valid:
                        return value
                except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                    pass
                if event.get("structured_pass") and event.get("finish_reason") != "length":
                    event.setdefault("retry","format")
                    continue
                event["invalid_json"] = True
                if workflow=="intent.route":raise ValueError("意图格式无效")
                if workflow and attempt == 0:
                    instruction = ("压缩回答到600字以内，最多4项判断、1条派单，保留依据、必需字段和未解决事项。"
                                   if workflow.startswith("learning.") else "按指定结构精简返回，选择理由不超过60字。")
                    if workflow.startswith(("path.", "team.")):
                        instruction = "保留原格式和全部必需字段，每项仅写一句。保留指定任务数量，减少重复，禁止附上原文全文。"
                    payload = dict(payload, max_tokens=max(cap, min(4800, cap + 1000)),
                                   messages=[{"role": "system", "content": system + "\n上次输出中断。只返回完整 JSON。" + instruction},
                                             {"role": "user", "content": json.dumps(smaller, ensure_ascii=False, separators=(',', ':'))}])
                elif stage and attempt == 0:
                    instruction = {'plan': '仅列最重要的四组资料和两个查询。',
                                   'profile': '本批每份有效材料保留一条短判断和连续原句，删除重复文字，保留来源编号，不再请求补查。',
                                   'review': '每项仅给 index、verdict 和不超过20字的 reason。'}[stage]
                    retry_system = system + '\n上次输出不完整。只返回完整 JSON。' + instruction
                    payload = dict(payload, max_tokens=min(4800, limits[stage]*2),
                                   messages=[{"role": "system", "content": retry_system},
                                             payload["messages"][1]])
                elif research:
                    # Only this failed unit is retried. Other validated batches remain untouched.
                    hint = ("仅返回1至2个合规查询，保持指定站点约束。" if research == "plan"
                            else "仅返回本批最关键的两条判断、对应逐字引文、来源编号和一句摘要。")
                    payload["messages"][0]["content"] = system + "\n上次返回不完整，保留 JSON 结构。" + hint
                    payload["max_tokens"] = 1600 if research == "plan" else 5600
                elif not stage:
                    payload["max_tokens"] = 4000
            except requests.RequestException as exc:
                event["error"] = "network_error"
                event["error_type"]=type(exc).__name__
                cause=exc
                chain=[]
                for _ in range(5):
                    chain.append(type(cause).__name__)
                    cause=cause.__cause__ or cause.__context__
                    if cause is None:break
                event["connection_causes"]=chain
                event["proxy_configured"]=bool(requests.utils.get_environ_proxies(self.url))
                # Retry a transient transport failure once, within the existing
                # two-attempt budget. Never disable TLS verification or retry a
                # certificate failure, account error or short intent deadline.
                transient = isinstance(exc, (requests.ConnectionError, requests.Timeout))
                if (attempt == 0 and workflow != "intent.route" and transient
                        and "CERTIFICATE_VERIFY_FAILED" not in str(exc).upper()):
                    event["retry"] = "transport"
                    check_stop()
                    time.sleep(0.7)
                    continue
                raise RuntimeError("无法连接模型服务，请检查网络和配置") from None
            finally:
                event["seconds"] = round(time.monotonic() - start, 3)
        raise IncompleteOutput("模型连续两次返回不完整或不合法的 JSON")


def structured_result(value, data, stage):
    """Check minimum coverage before the normal product/grounding validators."""
    if stage=="dispatch.reconcile":
        return (isinstance(value.get("answer"),str) and bool(value["answer"].strip())
                and isinstance(value.get("findings"),list) and all(isinstance(x,dict)
                    and isinstance(x.get("evidence_refs"),list) for x in value["findings"]))
    if stage=="report.compose":
        return isinstance(value.get("pages"),list) and len(value["pages"])==len(data["目录"])
    if stage in ("speak.turn","dialog.public","path.review"):
        return bool(isinstance(value.get("answer"),str) and value["answer"].strip())
    if stage=="intent.route":return bool(value.get("owner") and value.get("kind"))
    if stage=="dispatch.choose":
        pool=data.get("candidates") or []
        if not pool or "task_id" not in pool[0]:return type(value.get("index")) is int
        if not isinstance(value.get("reason"),str) or not value["reason"].strip():return False
        if value.get("decision") in ("reconsider","deliver"):return not data.get("reviewed")
        return (value.get("decision")=="execute" and bool(value.get("gain")) and
                any(all(value.get(k)==t[k] for k in ("task_id","role","action")) for t in pool))
    if stage=="dispatch.frontier":return isinstance(value.get("checks"),list) and bool(value["checks"])
    if stage=="dialog.check":return type(value.get("answered")) is bool
    if stage == "zhihu.plan":
        from .site_search import _terms
        rows = value.get("queries")
        return (isinstance(rows, list) and len(rows) == 3
                and all(isinstance(r, dict) and isinstance(r.get("angle"), str)
                        and _terms(r.get("terms")) for r in rows)
                and {r["angle"] for r in rows} == {"neutral", "opportunity", "risk"})
    if stage == "zhihu.select":
        from .zhihu import quoted
        pages = {p["id"]:p for p in data["摘要"]}
        rows = value.get("items")
        if not isinstance(rows,list) or len(rows)>6:return False
        # A bad item does not invalidate another independently anchored quotation.
        # select() repeats these checks and drops invalid and duplicate records.
        return not rows or any(isinstance(r,dict) and isinstance(r.get("id"),str)
                and r["id"] in pages and r.get("stance") in ("机会","风险","条件","中立")
                and 0 < len(quoted(r,pages[r["id"]]) or "") <= 220 for r in rows)
    if stage == "personal.plan":
        return isinstance(value.get("groups"),list) or isinstance(value.get("queries"),list)
    if stage == "personal.profile":
        from .personal.grounding import recover
        sources=data.get("本轮材料",{})
        return isinstance(value.get("claims"),list) and all(isinstance(c,dict)
            and c.get("source") in sources and recover(sources[c["source"]].get("text",""),c.get("quote"))
            for c in value["claims"])
    if stage == "personal.review":
        wanted={v["index"] for v in data.get("checks",[])}
        return isinstance(value.get("verdicts"),list) and wanted <= {v.get("index") for v in value["verdicts"] if isinstance(v,dict) and v.get("verdict") in ("supported","inferred","unsupported")}
    if stage == "solo.profile":
        return all(isinstance(value.get(k),list) and value[k] for k in ("projects","skills","resume","interview"))
    if stage=="research.plan":
        from .site_search import _terms, PRODUCT_CODE
        required=set(PRODUCT_CODE.findall(data.get("本轮",""))).intersection(data["产出规则"])
        return any(isinstance(q,dict) and isinstance(q.get("item"),str)
                   and q["item"] in data["产出规则"] and data["产出规则"][q["item"]][3]
                   and (not required or q["item"] in required) and _terms(q.get("terms"))
                   for q in value["queries"])
    from .personal.grounding import recover
    pages={p["id"]:p["text"] for p in data["检索结果"]}
    resources=stage=="path.resources"
    rows=value.get("resources") if resources else value["artifact"].get("findings")
    if not isinstance(rows,list):return False
    seen=set()
    for row in rows:
        if not isinstance(row,dict):return False
        refs=[row.get("id")] if resources else row.get("evidence_refs")
        if not isinstance(refs,list) or len(refs)!=1 or not isinstance(refs[0],str):return False
        if refs[0] not in pages or not isinstance(row.get("quote"),str) or not recover(pages[refs[0]],row["quote"]):
            return False
        if resources:
            if not row.get("chapter") or not row.get("use"):return False
        elif (not row.get("statement") or row.get("state")!="supported"
              or row.get("product") not in data["每条判断的product必选其一"]):
            return False
        seen.add(refs[0])
    return bool(seen) if stage=="research.report" else len(seen)>=min(2,len(pages))
