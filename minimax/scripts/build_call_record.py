#!/usr/bin/env python3
"""从已保存的 MiniMax 调用记录派生"回放源"。

用途：在没有 MiniMax API Key 的环境里，按记录复现同一次修改的完整输入输出，
让评审能离线核对"模型看到了什么"和"模型改了什么"。

两种用法：

1. 从真实调用记录派生（推荐，``--source``）::

       python scripts/build_call_record.py \
           --source evidence/minimax/minimax-call-T-001.json \
           --prompt evidence/context/context-T-001.md \
           --out evidence/minimax/minimax-replay-T-001.json

   真实调用记录里的 ``url`` / ``model`` / ``api_style`` / ``response.raw``
   （服务端原始报文）/ ``response.usage`` / ``rounds`` 全部原样保留，
   只把 ``request.user`` 换成本次实际组装出来的上下文。
   这样回放产出的证据仍然是"真实 API 调用"的完整记录。

2. 从零组装（只有提示词和输出文本时）::

       python scripts/build_call_record.py \
           --prompt evidence/context/context-T-001.md \
           --response evidence/minimax/minimax-response-T-001.txt \
           --model MiniMax-M3 \
           --out evidence/minimax/minimax-replay-T-001.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sddctx.prompts import SYSTEM_PROMPT  # noqa: E402

#: 从源记录里原样保留的字段
PRESERVED = (
    "url",
    "model",
    "api_style",
    "response",
    "rounds",
    "saved_at",
    "replayed_from",
)


def main() -> int:
    parser = argparse.ArgumentParser(description="组装 MiniMax 调用记录")
    parser.add_argument("--source", default=None, help="已保存的调用记录 JSON（推荐）")
    parser.add_argument("--prompt", default=None, help="投喂给模型的上下文 Markdown")
    parser.add_argument("--response", default=None, help="模型原始输出文本")
    parser.add_argument("--model", default=None)
    parser.add_argument("--out", required=True)
    parser.add_argument(
        "--mechanism",
        default="回放本次真实 MiniMax API 调用保存下来的模型响应（模型即本记录的 model 字段）",
        help="本次响应是如何产生的，例如所用的接入方式",
    )
    parser.add_argument("--api-style", default="anthropic")
    args = parser.parse_args()

    record: dict = {}
    if args.source:
        record = json.loads(Path(args.source).read_text(encoding="utf-8"))
        record = {key: value for key, value in record.items() if key in PRESERVED}
        record["replayed_from"] = str(args.source)

    if args.model:
        record["model"] = args.model
    record.setdefault("model", "MiniMax-M3")
    record.setdefault("api_style", args.api_style)
    record.setdefault("url", None)
    record.setdefault("rounds", [])
    record["mechanism"] = args.mechanism

    if args.prompt:
        prompt = Path(args.prompt).read_text(encoding="utf-8")
        record["request"] = {"system": SYSTEM_PROMPT, "user": prompt}
    else:
        record.setdefault("request", {"system": SYSTEM_PROMPT, "user": ""})

    if args.response:
        response_text = Path(args.response).read_text(encoding="utf-8")
        record["response"] = {"text": response_text, "usage": None, "raw": {}}

    record.setdefault("response", {"text": "", "usage": None, "raw": {}})
    if not record["response"].get("text"):
        print("错误：回放源里没有可用的模型输出文本", file=sys.stderr)
        return 1

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
