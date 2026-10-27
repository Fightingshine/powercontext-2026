"""证据日志：把每一步外部交互落成 JSONL，便于评审逐条核对。

每个事件包含 ``ts``、``event`` 与若干上下文字段。日志文件默认写在
``evidence/logs/sddctx-<时间戳>.jsonl``，同时在标准错误输出打印一行摘要。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config


class EvidenceLog:
    """JSONL 证据日志。"""

    def __init__(self, run_id: str | None = None, directory: Path | None = None) -> None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.run_id = run_id or stamp
        directory = directory or (config.EVIDENCE_DIR / "logs")
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / f"sddctx-{self.run_id}.jsonl"
        self._handle = self.path.open("a", encoding="utf-8")

    def event(self, event: str, **fields: Any) -> dict[str, Any]:
        """记录一条事件并返回该事件字典。"""
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "run_id": self.run_id,
            "event": event,
        }
        payload.update(fields)
        self._handle.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")
        self._handle.flush()
        summary = payload.get("summary")
        detail = f" | {summary}" if summary else ""
        print(f"[sddctx] {event}{detail}", file=sys.stderr)
        return payload

    def close(self) -> None:
        self._handle.close()

    def __enter__(self) -> "EvidenceLog":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
