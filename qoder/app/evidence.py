"""Small in-memory evidence log so reviewers can see seekdb/PowerContext calls."""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any

_LOCK = threading.Lock()
_EVENTS: deque[dict[str, Any]] = deque(maxlen=80)


def log(kind: str, summary: str, detail: dict[str, Any] | None = None) -> None:
    with _LOCK:
        _EVENTS.appendleft(
            {
                "time": time.strftime("%H:%M:%S"),
                "kind": kind,
                "summary": summary,
                "detail": detail or {},
            }
        )


def recent(limit: int = 30) -> list[dict[str, Any]]:
    with _LOCK:
        return list(_EVENTS)[:limit]


def clear() -> None:
    with _LOCK:
        _EVENTS.clear()
