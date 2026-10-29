"""Check retrieved source contents against the project version they describe."""

from __future__ import annotations

from pathlib import Path

from .importer import collect_project_chunks, parse_spec_file


def source_errors(
    context: dict, project_root: Path, *, spec_overrides: dict[str, Path] | None = None
) -> list[str]:
    """Validate every selected chunk, including its symbol and code line range.

    The optional specification overrides let the offline reviewer validate the
    specification-update stage against the delivered update and after snapshot.
    """
    chunks = collect_project_chunks(project_root)
    for relative, replacement in (spec_overrides or {}).items():
        chunks = [chunk for chunk in chunks if chunk["rel_path"] != relative]
        for chunk in parse_spec_file(replacement, replacement.parent):
            chunks.append({**chunk, "rel_path": relative})
    indexed: dict[tuple[str, str, str], list[dict]] = {}
    for chunk in chunks:
        key = (chunk["kind"], chunk["rel_path"], chunk["symbol"])
        indexed.setdefault(key, []).append(chunk)

    errors = []
    for category, kind in (("specs", "spec"), ("code", "code"), ("tests", "test")):
        for item in context.get(category, []):
            symbol = item.get("spec_id") if kind == "spec" else item.get("symbol")
            key = (kind, item.get("path"), symbol)
            matches = indexed.get(key, [])
            if not any(
                chunk["content"] == item.get("content")
                and (
                    kind == "spec"
                    or (chunk["start_line"], chunk["end_line"])
                    == (item.get("start_line"), item.get("end_line"))
                )
                for chunk in matches
            ):
                errors.append(
                    f"{kind} {item.get('path')}:{symbol} 与来源内容或行号不一致"
                )
    return errors
