"""PowerContext 客户端：保存并复用任务状态。

用到的 PowerContext HTTP 接口（1.4.x）：

============================  ==========================================
``GET  /health/ready``         探活
``POST /v1/scopes``            创建任务 Scope
``POST /v1/memory/remember``    写入任务状态（原子记忆）
``POST /v1/atomic-memory/list`` 列出任务状态
``POST /v1/atomic-memory/search`` 按查询检索任务状态
``POST /v1/context/prepare``   准备已保存的上下文（后续会话复用）
============================  ==========================================

只使用标准库 ``urllib``，不额外引入 HTTP 依赖。
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from . import config

_OPENER = build_opener(ProxyHandler({}))

STATE_KIND = "sdd_task_state"

_RE_PREPARED = re.compile(
    r"BEGIN_POWERCONTEXT_PREPARED_CONTEXT_V1\s*(\{.*\})\s*END_POWERCONTEXT_PREPARED_CONTEXT_V1", re.S
)


class PowerContextError(RuntimeError):
    """PowerContext 不可用或返回异常。"""


class MemoryClient:
    """任务状态的读写客户端。"""

    def __init__(self, base_url: str | None = None, scope_title: str | None = None) -> None:
        self.base_url = (base_url or config.POWERCONTEXT_URL).rstrip("/")
        self.scope_title = scope_title or config.SCOPE_TITLE
        self.scope_id: str | None = None
        config.ensure_dirs()
        self._load_scope()

    # ---------------------------------------------------------------- transport
    def _request(self, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        request = Request(
            self.base_url + path,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST" if body is not None else "GET",
        )
        try:
            with _OPENER.open(request, timeout=30) as response:
                raw = response.read().decode("utf-8")
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:400]
            raise PowerContextError(f"PowerContext {path} 返回 {exc.code}: {detail}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise PowerContextError(
                f"无法连接 PowerContext（{self.base_url}）：{exc}。请先启动 PowerContext 服务。"
            ) from exc
        try:
            return json.loads(raw) if raw else {}
        except ValueError as exc:
            raise PowerContextError(f"PowerContext {path} 返回非 JSON 数据") from exc

    def health(self) -> bool:
        try:
            self._request("/health/ready")
            return True
        except PowerContextError:
            return False

    # ------------------------------------------------------------------- scopes
    def _load_scope(self) -> None:
        if config.SCOPES_FILE.exists():
            try:
                data = json.loads(config.SCOPES_FILE.read_text(encoding="utf-8"))
                self.scope_id = data.get(self.scope_title)
            except (OSError, ValueError):
                self.scope_id = None

    def _save_scope(self) -> None:
        config.ensure_dirs()
        data: dict[str, Any] = {}
        if config.SCOPES_FILE.exists():
            try:
                data = json.loads(config.SCOPES_FILE.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
        data[self.scope_title] = self.scope_id
        config.SCOPES_FILE.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def ensure_scope(self) -> str:
        """复用或创建任务 Scope。"""
        if self.scope_id:
            return self.scope_id
        response = self._request(
            "/v1/scopes",
            {
                "title": self.scope_title,
                "summary": "SDD 上下文模块保存的任务进展、验证结果与待办事项",
                "idempotency_key": f"sddctx-{self.scope_title}",
            },
        )
        scope_id = response.get("scope_id")
        if not scope_id:
            raise PowerContextError("创建 Scope 失败：响应缺少 scope_id")
        self.scope_id = scope_id
        self._save_scope()
        return scope_id

    # ------------------------------------------------------------------ memory
    def remember(self, task_id: str, payload: dict[str, Any], reason: str | None = None) -> dict[str, Any]:
        """写入一条任务状态。"""
        scope_id = self.ensure_scope()
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        response = self._request(
            "/v1/memory/remember",
            {
                "scope_id": scope_id,
                "kind": STATE_KIND,
                "text": text,
                "reason": reason or f"sddctx 任务状态 {task_id}",
            },
        )
        return response

    def list_states(self, limit: int = 100) -> list[dict[str, Any]]:
        """列出全部任务状态。"""
        scope_id = self.ensure_scope()
        response = self._request(
            "/v1/atomic-memory/list", {"scope_id": scope_id, "limit": limit}
        )
        items = response.get("items") or []
        states = []
        for item in items:
            if item.get("kind") != STATE_KIND:
                continue
            try:
                payload = json.loads(item.get("text") or "{}")
            except ValueError:
                continue
            payload["_artifact"] = item.get("artifact")
            payload["_state"] = item.get("state")
            states.append(payload)
        states.sort(key=lambda item: str(item.get("updated_at") or ""))
        return states

    def get_state(self, task_id: str) -> dict[str, Any] | None:
        """按任务编号取回最新状态。"""
        matched = [item for item in self.list_states() if item.get("task_id") == task_id]
        return matched[-1] if matched else None

    def search_states(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """在任务状态中检索。"""
        scope_id = self.ensure_scope()
        response = self._request(
            "/v1/atomic-memory/search",
            {"scope_id": scope_id, "query": query, "limit": limit},
        )
        items = response.get("items") or response.get("hits") or []
        return items

    def prepare(self, query: str, max_bytes: int = 4000) -> dict[str, Any]:
        """准备已保存的上下文，供后续会话复用。"""
        scope_id = self.ensure_scope()
        response = self._request(
            "/v1/context/prepare",
            {"scope_id": scope_id, "query": query, "max_bytes": max_bytes},
        )
        content = response.get("content") or ""
        payload: dict[str, Any] = {}
        match = _RE_PREPARED.search(content)
        if match:
            try:
                payload = json.loads(match.group(1))
            except ValueError:
                payload = {}
        return {
            "status": response.get("status"),
            "bytes": len(content.encode("utf-8")),
            "items": payload.get("items") or [],
            "raw": content,
        }


def parse_prepared_items(content: str) -> list[str]:
    """从准备好的上下文里取出记忆条目文本。"""
    match = _RE_PREPARED.search(content or "")
    if not match:
        return []
    try:
        payload = json.loads(match.group(1))
    except ValueError:
        return []
    return [str(item.get("content")) for item in payload.get("items") or [] if item.get("content")]
