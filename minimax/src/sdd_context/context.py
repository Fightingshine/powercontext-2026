"""Assemble database-selected source evidence and persisted task progress."""

from __future__ import annotations

import asyncio
from pathlib import Path

from .project import digest, json_text, load_project, source_path
from .state import task_state
from .store import SeekDBStore, row_document


def prepare_context(
    store: SeekDBStore,
    root: Path,
    task: dict,
    state_directory: Path,
    *,
    max_bytes: int = 64_000,
) -> dict:
    if set(task) != {"task_id", "description", "query"} or any(
        not isinstance(task[key], str) or not task[key].strip() for key in task
    ):
        raise ValueError("任务需要 task_id、description、query 三个非空字符串")
    project = load_project(root)
    rows, trace = store.select(project.project_id, task["query"])
    if any(row["generation"] != project.generation for row in rows):
        raise ValueError("工程内容已变化，请重新 import；不返回过时的规格或代码")
    sources = []
    for row in rows:
        doc = row_document(row)
        path = source_path(project.root, doc.path)
        raw = path.read_bytes()
        if digest(raw) != doc.source_sha256:
            raise ValueError(f"来源已变化，请重新 import：{doc.path}")
        excerpt = "".join(raw.decode("utf-8").splitlines(keepends=True)[doc.start_line - 1 : doc.end_line])
        if excerpt != doc.content:
            raise ValueError(f"数据库引用与来源不一致：{doc.path}")
        sources.append({**doc.as_dict(), "relevance": row["relevance"]})
    state = asyncio.run(task_state(state_directory, project.project_id, task["task_id"]))
    result = {
        "schema": "minimax-sdd-context/v1",
        "project_id": project.project_id,
        "generation": project.generation,
        "task": task,
        "sources": sources,
        "retrieval": trace,
        "task_state": state,
        "next_actions": state["state"]["todo"]
        if state["state"] is not None
        else ["按规格实现任务并执行目标及回归测试"],
        "model_execution": {"status": "not_called", "provider": "MiniMax"},
    }
    if len(json_text(result).encode()) > max_bytes:
        raise ValueError("上下文超过字节预算；请收窄工程来源或提高 max_bytes，不截断必要证据")
    return result
