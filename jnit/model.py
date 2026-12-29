from .cancellation import check_stop
import json
import os
import time
from pathlib import Path

import requests
from dotenv import dotenv_values


class Model:
    def __init__(self):
        root = Path(__file__).resolve().parents[1]
        config = {**dotenv_values(root.parent / "jnit2" / ".env"),
                  **dotenv_values(root / ".env"), **os.environ}
        self.key = config.get("JNIT_LLM_API_KEY")
        self.name = config.get("JNIT_LLM_MODEL") or "deepseek-flash"
        self.url = (config.get("JNIT_LLM_BASE_URL") or "https://api.deepseek.com/v1").rstrip("/")
        self.calls = []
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
                json={"model": "deepseek-flash", "thinking": {"type": "disabled"},
                      "tools": [{"type": "deepseek_web_search"}, {"type": "deepseek_read_url"}],
                      "messages": [{"role": "system", "content": "围绕公开关键词联网检索。优先给出相关原始来源，不要补写未找到的事实。"},
                                   {"role": "user", "content": "请搜索并概括近期可核查的公开资料：" + query}]},
                timeout=(10, 90))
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

    def ask(self, system, data):
        payload = dict(model=self.name, temperature=0.2, max_tokens=2000,
                       response_format={"type": "json_object"},
                       messages=[{"role": "system", "content": system},
                                 {"role": "user", "content": json.dumps(data, ensure_ascii=False)}])
        for attempt in range(2):
            event = {"attempt": attempt + 1}
            self.calls.append(event)
            start = time.monotonic()
            try:
                check_stop()
                response = requests.post(self.url + "/chat/completions", json=payload,
                                         headers={"Authorization": "Bearer " + self.key},
                                         timeout=(10, 90))
                event["http_status"] = response.status_code
                if not response.ok:
                    raise RuntimeError("模型请求失败，HTTP " + str(response.status_code))
                body = response.json()
                event["usage"] = body.get("usage", {})
                choice = body["choices"][0]
                event["finish_reason"] = choice.get("finish_reason")
                try:
                    value = json.loads(choice["message"]["content"])
                    if isinstance(value, dict) and choice.get("finish_reason") != "length":
                        return value
                except (ValueError, TypeError):
                    pass
                event["invalid_json"] = True
                payload["max_tokens"] = 4000
            except requests.RequestException:
                event["error"] = "network_error"
                raise RuntimeError("无法连接模型服务，请检查网络和配置") from None
            finally:
                event["seconds"] = round(time.monotonic() - start, 3)
        raise RuntimeError("模型连续两次返回不完整或不合法的 JSON")
