#!/usr/bin/env python3
"""把"提示词 + 模型输出"组装成 ``sddctx patch --replay`` 可用的调用记录 JSON。

用途：在没有 MiniMax API Key 的环境里，按记录复现同一次修改的完整输入输出，
让评审能离线核对"模型看到了什么"和"模型改了什么"。

用法::

    python scripts/build_call_record.py \
        --prompt evidence/context/context-T-001.md \
        --response evidence/minimax/minimax-response-T-001.txt \
        --model MiniMax-M3 \
        --out evidence/minimax/minimax-call-T-001.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sddctx.prompts import SYSTEM_PROMPT  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="组装 MiniMax 调用记录")
    parser.add_argument("--prompt", required=True, help="投喂给模型的上下文 Markdown")
    parser.add_argument("--response", required=True, help="模型原始输出文本")
    parser.add_argument("--model", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument(
        "--mechanism",
        default="回放本次真实 MiniMax API 调用保存下来的模型响应（模型即本记录的 model 字段）",
        help="本次响应是如何产生的，例如所用的接入方式",
    )
    parser.add_argument("--api-style", default="anthropic")
    args = parser.parse_args()

    prompt = Path(args.prompt).read_text(encoding="utf-8")
    response = Path(args.response).read_text(encoding="utf-8")
    record = {
        "model": args.model,
        "api_style": args.api_style,
        "mechanism": args.mechanism,
        "request": {"system": SYSTEM_PROMPT, "user": prompt},
        "response": {
            "text": response,
            "usage": None,
            "raw": {"note": "本记录由 scripts/build_call_record.py 组装，不是 API 原始响应"},
        },
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
