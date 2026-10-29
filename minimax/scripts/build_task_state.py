"""Build the final task state from this run's actual commands and exit codes."""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path


def build_state(template: dict, logs: Path) -> dict:
    state = {**template, "done": [], "todo": [], "validation": []}
    steps = (
        ("01-seekdb-import", "已把 orderhub 的规格、源码与测试导入 seekdb 索引"),
        ("02-context", "已按任务描述检索出适用规格条目与相关代码、测试"),
        ("05-minimax-patch", "已落地模型补丁并通过本轮验证"),
        ("06-tests-after", "目标功能测试通过"),
        ("06b-tests-after-regression", "相关回归测试通过"),
    )
    for step, description in steps:
        path = logs / f"{step}.log"
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        codes = re.findall(r"^EXIT_CODE=(-?\d+)\s*$", text, re.M)
        code = int(codes[-1]) if codes else None
        if code == 0:
            state["done"].append(description)
        else:
            state["todo"].append(f"修复并重跑 {step}（退出码 {code}）")
        if step.startswith("06"):
            command = re.search(r"^### 命令: (.+)$", text, re.M)
            summaries = re.findall(r"^.*\b\d+ (?:passed|failed|errors?).*$", text, re.M)
            state["validation"].append(
                {
                    "command": command.group(1) if command else step,
                    "exit_code": code,
                    "result": summaries[-1].strip("= ")
                    if summaries
                    else "未取得测试结果",
                }
            )
    state["updated_at"] = (
        datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    )
    return state


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--logs", type=Path, required=True)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    state = build_state(
        json.loads(args.template.read_text(encoding="utf-8")), args.logs
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
