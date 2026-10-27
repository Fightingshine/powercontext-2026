"""工程资料导入：把规格、源码和测试切成条目写进 seekdb。

三类资料对应三种"条目"：

* ``spec``  —— 规格条目，解析 Markdown 的 ``## <编号> <标题>`` 小节，
  读取 ``- 规则：``、``- 相关符号：``、``- 相关测试：`` 三个字段。
  这三个字段是 SDD 的关键：规格负责声明自己约束哪些符号、由哪些测试验证。
* ``code``  —— 用 ``ast`` 解析 Python 文件，切出函数与方法（符号名带类前缀）。
* ``test``  —— 同样用 ``ast`` 切出测试函数。

每条记录都带 ``rel_path`` 与 ``start_line`` / ``end_line``，
上下文输出因此可以精确指到"哪个文件的哪几行"。
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

_RE_SPEC_HEADING = re.compile(r"^##\s+(?P<id>[A-Za-z0-9][A-Za-z0-9_\-]*)\s*(?P<title>.*)$")
_RE_RULE = re.compile(r"^-\s*规则[:：]\s*(?P<value>.+)$")
_RE_SYMBOLS = re.compile(r"^-\s*相关符号[:：]\s*(?P<value>.+)$")
_RE_TESTS = re.compile(r"^-\s*相关测试[:：]\s*(?P<value>.+)$")


def _split_values(raw: str) -> list[str]:
    """解析逗号/顿号/中文逗号分隔的列表。"""
    parts = re.split(r"[,，、;；]", raw)
    return [part.strip() for part in parts if part.strip()]


def _relative(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


# --------------------------------------------------------------------- specs
def parse_spec_file(path: Path, root: Path) -> list[dict[str, Any]]:
    """解析一个规格 Markdown 文件。"""
    text = path.read_text(encoding="utf-8")
    rel_path = _relative(path, root)
    chunks: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    body: list[str] = []

    def flush() -> None:
        nonlocal current, body
        if current is None:
            return
        current["content"] = "\n".join(body).strip()
        current["related_symbols"] = ",".join(current.pop("_symbols"))
        current["related_tests"] = ",".join(current.pop("_tests"))
        chunks.append(current)
        current = None
        body = []

    for line in text.splitlines():
        heading = _RE_SPEC_HEADING.match(line)
        if heading:
            flush()
            current = {
                "kind": "spec",
                "rel_path": rel_path,
                "symbol": heading.group("id"),
                "spec_id": heading.group("id"),
                "_symbols": [],
                "_tests": [],
                "start_line": 0,
                "end_line": 0,
            }
            body = [line]
            continue
        if current is None:
            continue
        rule = _RE_RULE.match(line)
        symbols = _RE_SYMBOLS.match(line)
        tests = _RE_TESTS.match(line)
        if rule:
            current["_rule"] = rule.group("value").strip()
            body.append(line)
        elif symbols:
            current["_symbols"].extend(_split_values(symbols.group("value")))
            body.append(line)
        elif tests:
            current["_tests"].extend(_split_values(tests.group("value")))
            body.append(line)
        else:
            body.append(line)
    flush()
    return chunks


# --------------------------------------------------------------------- python
def _class_stack_chunks(tree: ast.AST, source_lines: list[str]) -> list[dict[str, Any]]:
    """按类上下文切出函数/方法条目。"""
    chunks: list[dict[str, Any]] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                start = child.lineno
                header_end = child.end_lineno or start
                for item in child.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        header_end = item.lineno - 1
                        break
                chunks.append(
                    {
                        "kind": "code",
                        "symbol": f"{prefix}{child.name}",
                        "start_line": start,
                        "end_line": header_end,
                        "content": "\n".join(source_lines[start - 1 : header_end]),
                    }
                )
                visit(child, f"{prefix}{child.name}.")
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                start = child.lineno
                for decorator in child.decorator_list:
                    start = min(start, decorator.lineno)
                end = child.end_lineno or start
                chunks.append(
                    {
                        "kind": "code",
                        "symbol": f"{prefix}{child.name}",
                        "start_line": start,
                        "end_line": end,
                        "content": "\n".join(source_lines[start - 1 : end]),
                    }
                )
                visit(child, f"{prefix}{child.name}.")

    visit(tree, "")
    return chunks


def _module_header_end(tree: ast.Module) -> int:
    """返回模块头部（docstring + import 语句）的结束行号。"""
    end = 0
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            end = max(end, node.end_lineno or node.lineno)
            continue
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            end = max(end, node.end_lineno or node.lineno)
            continue
        break
    return end


def parse_python_file(path: Path, root: Path, kind: str) -> list[dict[str, Any]]:
    """解析一个 Python 文件，切出模块头部与函数/方法条目。"""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    source_lines = source.splitlines()
    rel_path = _relative(path, root)
    chunks: list[dict[str, Any]] = []

    header_end = _module_header_end(tree)
    if header_end > 0:
        chunks.append(
            {
                "kind": kind,
                "rel_path": rel_path,
                "symbol": "<module>",
                "spec_id": "",
                "related_symbols": "",
                "related_tests": "",
                "start_line": 1,
                "end_line": header_end,
                "content": "\n".join(source_lines[:header_end]),
            }
        )

    for chunk in _class_stack_chunks(tree, source_lines):
        chunk["kind"] = kind
        chunk["rel_path"] = rel_path
        chunk["symbol"] = chunk["symbol"]
        chunk["spec_id"] = ""
        chunk["related_symbols"] = ""
        chunk["related_tests"] = ""
        chunks.append(chunk)
    return chunks


# ------------------------------------------------------------------- project
def collect_project_chunks(project_root: Path) -> list[dict[str, Any]]:
    """收集一个业务工程的全部资料条目。"""
    project_root = Path(project_root)
    chunks: list[dict[str, Any]] = []

    specs_dir = project_root / "specs"
    if specs_dir.is_dir():
        for path in sorted(specs_dir.rglob("*.md")):
            chunks.extend(parse_spec_file(path, project_root))

    for source_dir, kind in ((project_root / "src", "code"), (project_root / "tests", "test")):
        if not source_dir.is_dir():
            continue
        for path in sorted(source_dir.rglob("*.py")):
            if path.name == "__init__.py":
                continue
            chunks.extend(parse_python_file(path, project_root, kind))

    return chunks


def import_project(
    store, project_root: Path, project_name: str
) -> dict[str, Any]:
    """把业务工程资料整体导入 seekdb 索引。"""
    chunks = collect_project_chunks(project_root)
    prepared = []
    for chunk in chunks:
        item = dict(chunk)
        item["project"] = project_name
        prepared.append(item)
    written = store.replace_project(project_name, prepared)
    by_kind: dict[str, int] = {}
    for chunk in prepared:
        by_kind[chunk["kind"]] = by_kind.get(chunk["kind"], 0) + 1
    return {
        "project": project_name,
        "project_root": str(Path(project_root)),
        "written": written,
        "by_kind": by_kind,
        "spec_ids": sorted({c["spec_id"] for c in prepared if c["kind"] == "spec"}),
    }
