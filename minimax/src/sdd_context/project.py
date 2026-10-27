"""Read a declared project snapshot and retain verifiable source locations."""

from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

KINDS = frozenset({"spec", "code", "test"})


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_text(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def source_path(root: Path, relative: str) -> Path:
    path = (root / relative).resolve()
    if Path(relative).is_absolute() or not path.is_relative_to(root.resolve()):
        raise ValueError(f"来源必须位于工程目录内：{relative}")
    if not path.is_file():
        raise ValueError(f"来源文件不存在：{relative}")
    return path


@dataclass(frozen=True)
class Document:
    document_id: str
    kind: str
    path: str
    symbol: str
    start_line: int
    end_line: int
    source_sha256: str
    content: str

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Project:
    root: Path
    project_id: str
    generation: str
    documents: tuple[Document, ...]


def load_project(root: Path) -> Project:
    root = root.resolve()
    manifest = json.loads(source_path(root, "project.json").read_text(encoding="utf-8"))
    project_id = manifest["project_id"]
    if not isinstance(project_id, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,96}", project_id):
        raise ValueError("project_id 必须为 1—96 位字母、数字、下划线、点或连字符")
    documents = []
    seen = set()
    for entry in manifest["sources"]:
        kind, relative = entry["kind"], entry["path"]
        if kind not in KINDS or relative in seen:
            raise ValueError(f"来源类型无效或路径重复：{relative}")
        seen.add(relative)
        path = source_path(root, relative)
        raw = path.read_bytes()
        if len(raw) > 128 * 1024:
            raise ValueError(f"单文件超过 128 KiB：{relative}")
        content = raw.decode("utf-8")
        if not content.strip():
            raise ValueError(f"来源为空：{relative}")
        lines = content.splitlines(keepends=True)
        spans = []
        if kind == "spec":
            headings = [(i, line.strip()) for i, line in enumerate(lines) if line.startswith("## ")]
            if not headings:
                raise ValueError(f"规格文件需要使用 ## 标记规格条目：{relative}")
            for n, (start, title) in enumerate(headings):
                end = headings[n + 1][0] if n + 1 < len(headings) else len(lines)
                spans.append((title[3:], start + 1, end, "".join(lines[start:end])))
        else:
            symbols = []
            if path.suffix == ".py":
                symbols = [
                    node.name
                    for node in ast.parse(content).body
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                ]
            spans.append((", ".join(symbols) or path.name, 1, len(lines), content))
        for symbol, start, end, text in spans:
            documents.append(
                Document(
                    document_id=digest(f"{relative}\0{symbol}".encode()),
                    kind=kind,
                    path=relative,
                    symbol=symbol,
                    start_line=start,
                    end_line=end,
                    source_sha256=digest(raw),
                    content=text,
                )
            )
    if {doc.kind for doc in documents} != KINDS:
        raise ValueError("工程必须同时声明 spec、code 和 test 来源")
    if len({doc.document_id for doc in documents}) != len(documents):
        raise ValueError("来源条目重名，无法形成唯一引用")
    generation = digest(json_text([doc.as_dict() for doc in documents]).encode())
    return Project(root, project_id, generation, tuple(documents))


def query_terms(query: str) -> list[str]:
    terms = list(dict.fromkeys(re.findall(r"[a-zA-Z][a-zA-Z0-9_]{1,63}|[\u4e00-\u9fff]{2,32}", query.lower())))
    if not terms or len(terms) > 32:
        raise ValueError("查询需要包含 1—32 个英文标识词或中文词组")
    return terms
