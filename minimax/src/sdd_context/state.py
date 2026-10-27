"""Persist task records through the pinned, unmodified PowerContext Runtime."""

from __future__ import annotations

import os
from pathlib import Path

from powercontext.builtin.artifacts.memory import MemoryEntryInput
from powercontext.builtin.persistence.sqlite import SQLiteConfig
from powercontext.builtin.runtime import BuiltinConfig, RememberMemoryRequest, open_builtin_runtime
from powercontext.builtin.scope import ScopeDraft

from .project import digest, json_text


def validate_record(record: dict) -> None:
    if not isinstance(record, dict) or set(record) != {"done", "todo", "verification"}:
        raise ValueError("状态必须且只能包含 done、todo、verification")
    for field in ("done", "todo"):
        if not isinstance(record[field], list) or any(not isinstance(v, str) or not v.strip() for v in record[field]):
            raise ValueError(f"{field} 必须为非空字符串组成的列表")
    if not isinstance(record["verification"], list):
        raise ValueError("verification 必须为列表")
    for result in record["verification"]:
        if not isinstance(result, dict) or set(result) != {"command", "exit_code", "code_sha256"}:
            raise ValueError("验证记录需要 command、exit_code、code_sha256")
        if (
            not isinstance(result["command"], list)
            or not result["command"]
            or any(not isinstance(arg, str) or not arg for arg in result["command"])
        ):
            raise ValueError("command 必须为非空参数列表")
        if type(result["exit_code"]) is not int or not -255 <= result["exit_code"] <= 255:
            raise ValueError("exit_code 必须是有效退出码")
        if (
            not isinstance(result["code_sha256"], str)
            or len(result["code_sha256"]) != 64
            or any(ch not in "0123456789abcdef" for ch in result["code_sha256"])
        ):
            raise ValueError("code_sha256 必须为实际代码快照 SHA256")
    if len(json_text(record).encode()) > 24_000:
        raise ValueError("任务状态超过 24000 bytes")


async def task_state(directory: Path, project_id: str, task_id: str, record: dict | None = None) -> dict:
    import json

    if not task_id.strip() or len(task_id) > 128:
        raise ValueError("task_id 需要 1—128 个字符")
    if record is not None:
        validate_record(record)
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    identity = digest(json_text([project_id, task_id]).encode())
    config = BuiltinConfig(database=SQLiteConfig(url=f"sqlite+aiosqlite:///{directory / 'powercontext.db'}"))
    async with open_builtin_runtime(config, scheduler_path=directory / "scheduler.db") as runtime:
        scope = await runtime.scopes.create(
            ScopeDraft(
                title=f"SDD task {identity[:16]}",
                summary="工程任务的进展、待办及实际验证结果。",
                idempotency_key=f"minimax-sdd:{identity}",
            )
        )
        memory = runtime.memory.for_scope(scope.scope_id)
        if record is not None:
            await memory.remember(
                RememberMemoryRequest(
                    entries=(
                        MemoryEntryInput(
                            kind="task-state",
                            text=json_text(record),
                        ),
                    )
                )
            )
        page = await memory.list()
        entries = [item for item in page.entries if item.entry.kind == "task-state"]
        latest = max(entries, key=lambda item: item.entry.created_in_revision, default=None)
        return {
            "backend": "powercontext",
            "scope_id": scope.scope_id,
            "process_id": os.getpid(),
            "state": None if latest is None else json.loads(latest.entry.text),
            "citation": None if latest is None else latest.citation.model_dump(mode="json"),
        }
