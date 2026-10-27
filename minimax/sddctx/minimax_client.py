"""MiniMax 客户端：让 MiniMax 参与本次任务的代码修改。

支持两种协议：

* ``anthropic`` —— ``POST {base}/messages``，请求头 ``x-api-key``；
* ``openai``    —— ``POST {base}/chat/completions``，请求头 ``Authorization: Bearer``。

凭据从环境变量读取，仓库里只保留占位示例，不提交真实 Key。
每次调用都会把**完整请求**（系统提示 + 用户提示，即上下文模块组装出来的开发上下文）
和**完整响应**保存成 JSON，便于评审核对"模型看到了什么、改了什么"。
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from . import config

_OPENER = build_opener(ProxyHandler({}))


class MiniMaxError(RuntimeError):
    """MiniMax 调用失败。"""


class MiniMaxClient:
    """MiniMax Messages / Chat Completions 客户端。"""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        style: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self.base_url = (base_url if base_url is not None else config.MINIMAX_BASE_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else config.MINIMAX_API_KEY
        self.model = model or config.MINIMAX_MODEL
        self.style = (style or config.MINIMAX_API_STYLE).lower()
        self.timeout = timeout or config.MINIMAX_TIMEOUT

    # ------------------------------------------------------------------ setup
    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.api_key)

    def describe(self) -> dict[str, Any]:
        return {
            "base_url": self.base_url or None,
            "model": self.model,
            "api_style": self.style,
            "has_api_key": bool(self.api_key),
            "configured": self.configured,
        }

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.style == "anthropic":
            headers["x-api-key"] = self.api_key
            version = os.environ.get("MINIMAX_ANTHROPIC_VERSION")
            if version:
                headers["anthropic-version"] = version
        else:
            headers["Authorization"] = f"Bearer {self.api_key}"
        extra = os.environ.get("MINIMAX_EXTRA_HEADERS")
        if extra:
            try:
                headers.update(json.loads(extra))
            except ValueError:
                pass
        return headers

    # ------------------------------------------------------------------- call
    def complete(self, system: str, user: str, max_tokens: int = 16000) -> dict[str, Any]:
        """调用 MiniMax，返回文本与可核对的请求/响应记录。"""
        if not self.configured:
            raise MiniMaxError(
                "MiniMax 未配置：请设置环境变量 MINIMAX_BASE_URL 与 MINIMAX_API_KEY"
                "（占位示例见 minimax/.env.example，真实凭据不要提交到仓库）。"
            )

        if self.style == "anthropic":
            url = f"{self.base_url}/messages"
            body: dict[str, Any] = {
                "model": self.model,
                "max_tokens": max_tokens,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            }
        else:
            url = f"{self.base_url}/chat/completions"
            body = {
                "model": self.model,
                "max_tokens": max_tokens,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            }

        request = Request(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), headers=self._headers(), method="POST")
        try:
            with _OPENER.open(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:800]
            raise MiniMaxError(f"MiniMax 返回 {exc.code}: {detail}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise MiniMaxError(f"无法连接 MiniMax（{url}）：{exc}") from exc

        data = json.loads(raw)
        text = self._extract_text(data)
        return {
            "url": url,
            "model": self.model,
            "api_style": self.style,
            "request": {"system": system, "user": user},
            "response": {"text": text, "usage": data.get("usage"), "raw": data},
        }

    @staticmethod
    def _extract_text(data: dict[str, Any]) -> str:
        content = data.get("content")
        if isinstance(content, list):
            return "".join(
                block.get("text", "") for block in content if isinstance(block, dict) and block.get("type") == "text"
            )
        choices = data.get("choices") or []
        if choices:
            message = choices[0].get("message") or {}
            if isinstance(message.get("content"), str):
                return message["content"]
        return ""


def save_record(record: dict[str, Any], directory: Path | None = None, name: str = "minimax-call") -> Path:
    """把一次调用记录写成 JSON 文件，返回路径。"""
    directory = directory or (config.EVIDENCE_DIR / "minimax")
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).astimezone().strftime("%Y%m%d-%H%M%S")
    path = directory / f"{name}-{stamp}.json"
    payload = dict(record)
    payload["saved_at"] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
