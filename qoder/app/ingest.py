"""Read course materials and split them into retrieval chunks."""

from __future__ import annotations

import io
import re
from pathlib import Path

from .config import CHUNK_MAX_CHARS, CHUNK_OVERLAP

_RE_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*\S)\s*$")
_RE_SENTENCE = re.compile(r"(?<=[。！？；!?;])")


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def extract_pdf(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise RuntimeError("读取 PDF 需要 pypdf，请先安装依赖（见 README）") from exc

    reader = PdfReader(io.BytesIO(data))
    pages = []
    for number, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        if text.strip():
            pages.append(f"## 第 {number} 页\n{text.strip()}")
    return "\n\n".join(pages)


def extract_text(filename: str, data: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        return extract_pdf(data)
    return decode_text(data)


def _split_long(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    sentences = [s for s in _RE_SENTENCE.split(text) if s]
    parts: list[str] = []
    buffer = ""
    for sentence in sentences:
        if buffer and len(buffer) + len(sentence) > max_chars:
            parts.append(buffer)
            buffer = sentence
        else:
            buffer += sentence
    if buffer:
        parts.append(buffer)
    return parts


def _last_sentence(text: str, limit: int) -> str:
    sentences = [item.strip() for item in _RE_SENTENCE.split(text) if item.strip()]
    if not sentences:
        return ""
    candidate = sentences[-1]
    if 20 <= len(candidate) <= limit and candidate[-1] in "。！？；!?;":
        return candidate
    return ""


def chunk_text(
    text: str, max_chars: int = CHUNK_MAX_CHARS, overlap: int = CHUNK_OVERLAP
) -> list[dict[str, str]]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    chapter = "全文"
    buffer: list[str] = []
    chunks: list[dict[str, str]] = []

    def flush(carry_overlap: bool) -> None:
        nonlocal buffer
        content = "\n".join(buffer).strip()
        buffer = []
        if not content:
            return
        head = f"【{chapter}】" if chapter != "全文" else ""
        for piece in _split_long(content, max_chars):
            piece = piece.strip()
            if len(piece) < 20:
                continue
            chunks.append({"text": f"{head}{piece}", "chapter": chapter})
        if carry_overlap and overlap > 0:
            tail = _last_sentence(content, overlap)
            if tail:
                buffer = [tail]

    for line in lines:
        match = _RE_HEADING.match(line)
        if match:
            flush(carry_overlap=False)
            chapter = match.group(2).strip()
            continue
        if not line.strip():
            buffer.append("")
            if sum(len(item) for item in buffer) >= max_chars:
                flush(carry_overlap=True)
            continue
        buffer.append(line)
        if sum(len(item) for item in buffer) >= max_chars:
            flush(carry_overlap=True)
    flush(carry_overlap=False)

    for index, chunk in enumerate(chunks):
        chunk["index"] = str(index)
    return chunks


def load_sample_files(samples_dir: Path) -> list[dict[str, object]]:
    materials: list[dict[str, object]] = []
    for path in sorted(samples_dir.glob("*.md")):
        text = decode_text(path.read_bytes())
        materials.append(
            {
                "course": path.stem,
                "source": path.name,
                "text": text,
                "chunks": chunk_text(text),
            }
        )
    return materials
