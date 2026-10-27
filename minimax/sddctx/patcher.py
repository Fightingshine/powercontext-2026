"""补丁解析与落地。

模型输出支持两种格式：

1. **整文件替换**（首选，落地最稳）::

       <<<FILE: src/orderhub/repository.py>>>
   ...完整文件内容...
       <<<END FILE>>>

2. **统一 diff**（``--- a/xxx`` / ``+++ b/xxx`` 形式），用内置的 hunk 应用器落地。

两种格式最终都产出"路径 → 新内容"的映射，再由本模块写回磁盘并生成统一 diff。
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Any

_RE_FILE_BLOCK = re.compile(
    r"<<<FILE:\s*(?P<path>[^\r\n>]+?)\s*>>>\r?\n(?P<body>.*?)(?:\r?\n<<<END FILE>>>|\Z)",
    re.S,
)
_RE_DIFF_HEADER = re.compile(r"^---\s+(?P<old>\S+)\s*\r?\n\+\+\+\s+(?P<new>\S+)\s*$", re.M)


def extract_file_blocks(text: str) -> dict[str, str]:
    """从模型输出里提取 ``<<<FILE: ...>>>`` 整文件块。"""
    blocks: dict[str, str] = {}
    for match in _RE_FILE_BLOCK.finditer(text or ""):
        path = match.group("path").strip()
        body = match.group("body")
        if body.endswith("\n"):
            body = body[:-1]
        blocks[path] = body
    return blocks


def parse_unified_diff(text: str) -> dict[str, str]:
    """解析统一 diff 并还原出每个文件的新内容。"""
    results: dict[str, str] = {}
    lines = (text or "").splitlines()
    index = 0
    while index < len(lines):
        header = _RE_DIFF_HEADER.match(lines[index])
        if not header:
            index += 1
            continue
        new_path = header.group("new").strip()
        if new_path.startswith("b/"):
            new_path = new_path[2:]
        index += 1
        hunks: list[list[str]] = []
        current: list[str] | None = None
        while index < len(lines):
            line = lines[index]
            if line.startswith("@@"):
                current = []
                hunks.append(current)
                index += 1
                continue
            if line.startswith("--- ") or line.startswith("+++ ") or line.startswith("diff "):
                break
            if current is not None and line[:1] in (" ", "+", "-", "\\"):
                current.append(line)
            index += 1
        if not hunks:
            continue
        results[new_path] = _apply_hunks("", hunks)
    return results


def _apply_hunks(original: str, hunks: list[list[str]]) -> str:
    """把 hunk 应用到原文（原文为空时按纯新增处理）。"""
    source = original.splitlines()
    output: list[str] = []
    cursor = 0
    for hunk in hunks:
        header = hunk[0] if hunk and hunk[0].startswith("@@") else ""
        match = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", header)
        if not match:
            continue
        start = int(match.group(1)) - 1
        output.extend(source[cursor:start])
        cursor = start
        for line in hunk[1:]:
            if not line:
                continue
            tag, payload = line[0], line[1:]
            if tag == " ":
                if cursor < len(source):
                    output.append(source[cursor])
                else:
                    output.append(payload)
                cursor += 1
            elif tag == "-":
                cursor += 1
            elif tag == "+":
                output.append(payload)
    output.extend(source[cursor:])
    return "\n".join(output) + "\n"


def extract_changes(text: str) -> dict[str, str]:
    """从模型输出里提取"路径 → 新内容"，优先使用整文件块。"""
    blocks = extract_file_blocks(text)
    if blocks:
        return blocks
    return parse_unified_diff(text)


def render_diff(path: str, before: str, after: str) -> str:
    """生成统一 diff 文本。"""
    diff = difflib.unified_diff(
        before.splitlines(keepends=True),
        after.splitlines(keepends=True),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
        n=3,
    )
    return "".join(diff)


def apply_changes(project_root: Path, changes: dict[str, str], dry_run: bool = False) -> dict[str, Any]:
    """把改动写入工程目录，返回逐文件的前后快照与 diff。"""
    project_root = Path(project_root)
    applied: list[dict[str, Any]] = []
    for relative, content in sorted(changes.items()):
        target = (project_root / relative).resolve()
        try:
            target.relative_to(project_root.resolve())
        except ValueError as exc:
            raise ValueError(f"拒绝写入工程目录之外的路径: {relative}") from exc
        before = target.read_text(encoding="utf-8") if target.exists() else ""
        after = content if content.endswith("\n") else content + "\n"
        if not dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(after, encoding="utf-8")
        applied.append(
            {
                "path": relative,
                "before": before,
                "after": after,
                "created": not target.exists(),
                "diff": render_diff(relative, before, after),
            }
        )
    return {"applied": applied, "dry_run": dry_run}


def combined_diff(applied: list[dict[str, Any]]) -> str:
    return "".join(item["diff"] for item in applied)
