"""PowerContext HTTP client: learner scope, memory writes and context recall."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from .config import DATA_DIR, POWERCONTEXT_URL
from .evidence import log

_OPENER = build_opener(ProxyHandler({}))
_LOCK = threading.Lock()
_RE_PREPARED = re.compile(
    r"BEGIN_POWERCONTEXT_PREPARED_CONTEXT_V1\s*(\{.*\})\s*END_POWERCONTEXT_PREPARED_CONTEXT_V1",
    re.S,
)


def parse_prepared(content: str) -> list[str]:
    """Extract memory item texts from a prepared-context envelope."""
    match = _RE_PREPARED.search(content or "")
    if not match:
        return []
    try:
        payload = json.loads(match.group(1))
    except ValueError:
        return []
    items = []
    for item in payload.get("items") or []:
        text = item.get("content")
        if text:
            items.append(str(text))
    return items


class PowerContextError(RuntimeError):
    pass


class MemoryClient:
    def __init__(self, base_url: str = POWERCONTEXT_URL, data_dir: Path = DATA_DIR) -> None:
        self.base_url = base_url.rstrip("/")
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._scope_file = self.data_dir / "scopes.json"
        self._scopes: dict[str, str] = {}
        if self._scope_file.exists():
            try:
                self._scopes = json.loads(self._scope_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._scopes = {}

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
            with _OPENER.open(request, timeout=15) as response:
                raw = response.read().decode("utf-8")
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:400]
            raise PowerContextError(f"PowerContext {path} 返回 {exc.code}: {detail}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise PowerContextError(f"无法连接 PowerContext（{self.base_url}）：{exc}") from exc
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
    def ensure_scope(self, learner: str) -> str:
        learner = learner.strip() or "guest"
        with _LOCK:
            if learner in self._scopes:
                return self._scopes[learner]
            scope = self._request(
                "/v1/scopes",
                {
                    "title": f"期末复习教练 · {learner}",
                    "summary": "RecallCoach 学习记忆：薄弱点、掌握情况、复习偏好与进度",
                    "idempotency_key": f"recallcoach-learner-{learner}",
                },
            )
            scope_id = scope.get("scope_id")
            if not scope_id:
                raise PowerContextError("创建 Scope 失败：响应缺少 scope_id")
            self._scopes[learner] = scope_id
            self._scope_file.write_text(
                json.dumps(self._scopes, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            log("powercontext", f"创建/复用记忆 Scope：{learner}", {"scope_id": scope_id})
            return scope_id

    # ------------------------------------------------------------------ memory
    def remember(
        self,
        learner: str,
        kind: str,
        text: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        scope_id = self.ensure_scope(learner)
        if len(text.encode("utf-8")) > 8000:
            text = text.encode("utf-8")[:7800].decode("utf-8", errors="ignore")
        response = self._request(
            "/v1/memory/remember",
            {"scope_id": scope_id, "kind": kind, "text": text, "reason": reason},
        )
        records = response.get("records") or []
        log(
            "powercontext",
            f"写入记忆（{kind}）：{text[:48]}",
            {"scope_id": scope_id, "records": len(records)},
        )
        return response

    def list_memories(
        self, learner: str, kind: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        scope_id = self.ensure_scope(learner)
        payload: dict[str, Any] = {"scope_id": scope_id, "limit": limit}
        if kind:
            payload["kind"] = kind
        response = self._request("/v1/atomic-memory/list", payload)
        items = response.get("items") or []
        log("powercontext", f"读取记忆列表：{len(items)} 条", {"scope_id": scope_id})
        return items

    def search_memories(
        self, learner: str, query: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        scope_id = self.ensure_scope(learner)
        response = self._request(
            "/v1/atomic-memory/search",
            {"scope_id": scope_id, "query": query, "limit": limit},
        )
        hits = response.get("items") or response.get("hits") or []
        log("powercontext", f"检索记忆：{query[:36]}（{len(hits)} 条）", {"scope_id": scope_id})
        return hits

    def prepare(self, learner: str, query: str, max_bytes: int = 6000) -> dict[str, Any]:
        scope_id = self.ensure_scope(learner)
        response = self._request(
            "/v1/context/prepare",
            {"scope_id": scope_id, "query": query, "max_bytes": max_bytes},
        )
        content = response.get("content") or ""
        log(
            "powercontext",
            f"准备上下文：{query[:36]}",
            {
                "scope_id": scope_id,
                "status": response.get("status"),
                "bytes": len(content.encode("utf-8")),
            },
        )
        return response

    def scope_id(self, learner: str) -> str:
        return self.ensure_scope(learner)
