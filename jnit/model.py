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
        self.name = config.get("JNIT_LLM_MODEL") or "deepseek-chat"
        self.url = (config.get("JNIT_LLM_BASE_URL") or "https://api.deepseek.com/v1").rstrip("/")
        self.calls = []
        if not self.key:
            raise ValueError("请在 .env 或环境变量中设置 JNIT_LLM_API_KEY")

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
