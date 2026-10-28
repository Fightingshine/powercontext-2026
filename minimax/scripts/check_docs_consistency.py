#!/usr/bin/env python3
"""文档与证据一致性检查。

赛题的验收项只有六条，但"文档里写的数字和 ``evidence/`` 里对不上"同样会被评审抓到。
本脚本把证据里的关键实测值抽出来，逐条检查它们是否真的出现在文档里，
避免重跑之后文档悄悄过期。

用法::

    python scripts/check_docs_consistency.py

退出码 0 = 全部一致，1 = 有对不上的地方（会把差在哪一条打印出来）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EV = ROOT / "evidence"
DOCS = [
    ROOT / "docs" / "TECH_USAGE_LOG.md",
    ROOT / "docs" / "TECH_DESIGN.md",
    ROOT / "docs" / "VALIDATION_SAMPLE.md",
    ROOT / "README.md",
    ROOT / "SUBMISSION.md",
    EV / "README.md",
]

problems: list[str] = []
checked = 0


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def expect(label: str, value: object, docs: list[Path] | None = None) -> None:
    """要求 value 出现在指定文档里（默认全部文档）。"""
    global checked
    checked += 1
    text = value if isinstance(value, str) else str(value)
    for doc in docs or DOCS:
        if text in doc.read_text(encoding="utf-8"):
            return
    problems.append(f"{label}: 文档里找不到 {text!r}")


def main() -> int:
    call = load(EV / "minimax" / "minimax-call-T-001.json") or {}
    rounds = load(EV / "minimax" / "rounds-T-001.json") or []
    ctx = load(EV / "context" / "context-T-001.json") or {}
    usage_log = ROOT / "docs" / "TECH_USAGE_LOG.md"

    # 模型与调用地址
    expect("模型名", call.get("model", ""))
    expect("调用地址", call.get("url", ""), [usage_log])

    # 服务端原始报文
    raw = (call.get("response") or {}).get("raw") or {}
    if raw.get("id"):
        expect("服务端报文 id", raw["id"], [usage_log])
    if (raw.get("usage") or {}).get("input_tokens"):
        expect("服务端 usage.input_tokens", raw["usage"]["input_tokens"], [usage_log])

    # 逐轮：文件名、token、退出码
    for item in rounds:
        name = Path(item["record"]).name
        expect(f"第 {item['round']} 轮记录文件名", name, [usage_log])
        usage = item.get("usage") or {}
        if usage.get("input_tokens"):
            expect(f"第 {item['round']} 轮 input_tokens", usage["input_tokens"], [usage_log])
        if usage.get("output_tokens"):
            expect(f"第 {item['round']} 轮 output_tokens", usage["output_tokens"], [usage_log])

    # 上下文规模与投喂输入的三个版本
    counts = ctx.get("counts") or {}
    for key in ("specs", "code", "tests"):
        if counts.get(key):
            expect(f"上下文 {key} 条数", counts[key])

    md_path = EV / "context" / "context-T-001.md"
    if md_path.exists():
        expect("context-T-001.md 长度", len(md_path.read_text(encoding="utf-8")), [usage_log])
    expect("canonical request.user 长度", len((call.get("request") or {}).get("user", "")), [usage_log])
    for record in sorted((EV / "minimax").glob("minimax-T-001-round*.json")):
        rec = load(record) or {}
        expect(
            f"{record.name} request.user 长度",
            len((rec.get("request") or {}).get("user", "")),
            [usage_log],
        )

    # 导入统计
    import_log = (EV / "logs" / "01-seekdb-import.log")
    if import_log.exists():
        text = import_log.read_text(encoding="utf-8")
        if '"written"' in text:
            written = text.split('"written":')[1].split(",")[0].strip()
            expect("导入条目总数", written, [usage_log])

    # 规格全文得分
    for spec in ctx.get("specs", []):
        score = spec.get("fulltext_score")
        if score is not None:
            expect(f"{spec['spec_id']} 全文得分", f"{score:.2f}", [usage_log])

    # 任务状态写入的 scope
    state_log = EV / "logs" / "04-state-save-initial.log"
    if state_log.exists():
        text = state_log.read_text(encoding="utf-8")
        if '"scope_id"' in text:
            scope = text.split('"scope_id":')[1].split(",")[0].strip().strip('"')
            expect("Scope id", scope, [usage_log])

    print(f"检查了 {checked} 项文档-证据对应关系")
    if problems:
        print(f"\n发现 {len(problems)} 处不一致：")
        for item in problems:
            print(f"  - {item}")
        return 1
    print("文档与证据完全一致")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
