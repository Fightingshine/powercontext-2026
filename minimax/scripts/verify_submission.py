#!/usr/bin/env python3
"""验收项自查：把赛题六项必做项逐条对着 evidence/ 里的产物核对。

用法::

    python scripts/verify_submission.py

产出 ``evidence/verify/verification-report.json``，并以退出码表示总体结论
（0 = 全部通过，1 = 存在未通过项）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE_ROOT))

from sddctx.context import check_required
from sddctx.patcher import extract_changes, render_diff
from sddctx.validation import source_errors

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--root", type=Path, default=PACKAGE_ROOT, help="待核验的 minimax 交付目录")
ROOT = parser.parse_args().root.resolve()
EV = ROOT / "evidence"
LOG_DIR = EV / "logs"

results: list[dict] = []


def check(item: str, passed: bool, detail: str, evidence: list[str]) -> None:
    results.append(
        {"item": item, "passed": bool(passed), "detail": detail, "evidence": evidence}
    )
    print(f"[{'PASS' if passed else 'FAIL'}] {item} — {detail}")


def read_log(name: str) -> str:
    path = LOG_DIR / name
    return path.read_text(encoding="utf-8") if path.exists() else ""


def exit_code_of(name: str) -> int | None:
    text = read_log(name)
    match = re.search(r"EXIT_CODE=(\d+)", text)
    return int(match.group(1)) if match else None


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


# ----------------------------------------------------------- 1. 能够运行
expected_exit = {
    "00-environment.log": 0,
    "01-seekdb-import.log": 0,
    "02-context.log": 0,
    "03-tests-before.log": 1,
    "03b-tests-before-regression.log": 0,
    "04a-state-list-before.log": 0,
    "04-state-save-initial.log": 0,
    "05-minimax-patch.log": 0,
    "06-tests-after.log": 0,
    "06b-tests-after-regression.log": 0,
    "06c-build-final-state.log": 0,
    "07-state-save-final.log": 0,
    "08-state-show-after-restart.log": 0,
    "09-context-with-state.log": 0,
    "10-spec-update-import.log": 0,
    "11-spec-update-context.log": 0,
    "12-spec-restore-import.log": 0,
    "13-status.log": 0,
}
# 说明：14-verify-submission.log 由本脚本自身产生，运行时尚未落盘，因此不纳入检查。
missing = [name for name in expected_exit if not (LOG_DIR / name).exists()]
mismatched = {
    name: (exit_code_of(name), want)
    for name, want in expected_exit.items()
    if (LOG_DIR / name).exists() and exit_code_of(name) != want
}
check(
    "能够运行",
    not missing and not mismatched,
    f"{len(expected_exit)} 个步骤日志全部就位，退出码与预期一致"
    f"（缺 {len(missing)} 个，退出码不符 {len(mismatched)} 个；"
    f"14-verify-submission.log 由本脚本自身产出，不参与检查）",
    [f"evidence/logs/{name}" for name in expected_exit],
)

# --------------------------------------------------- 2. MiniMax 实际参与
call = load_json(EV / "minimax" / "minimax-call-T-001.json") or {}
request_user = call.get("request", {}).get("user", "")
response_text = call.get("response", {}).get("text", "")
raw_response = call.get("response", {}).get("raw", {}) or {}
diff_text = (EV / "diffs" / "T-001.diff").read_text(encoding="utf-8") if (EV / "diffs" / "T-001.diff").exists() else ""
model_name = call.get("model", "")
url = call.get("url", "")
rounds = call.get("rounds") or load_json(EV / "minimax" / "rounds-T-001.json") or []
has_spec_in_prompt = "SPEC-Q-003" in request_user
has_file_block = "<<<FILE: src/orderhub/repository.py>>>" in response_text
diff_has_change = "+        channel: str | None = None," in diff_text
model_changes = extract_changes(response_text)
model_files_match = bool(model_changes) and all(
    (EV / "snapshots" / "after" / relative).is_file()
    and (content if content.endswith("\n") else content + "\n")
    == (EV / "snapshots" / "after" / relative).read_text(encoding="utf-8")
    for relative, content in model_changes.items()
)
# 真实 API 调用：记录里有服务端地址，且原始响应里有服务端返回的报文
real_api = url.startswith("https://") and "minimax" in url.lower()
has_raw_response = bool(raw_response) and ("usage" in raw_response or "id" in raw_response)
last_round = rounds[-1] if rounds else {}
final_verified = last_round.get("verify_exit_code") == 0
# 回放模式下另有一份 .replay 产物；它同样要自证"落地后验证通过"
replay = load_json(EV / "minimax" / "minimax-call-T-001.replay.json") or {}
replay_rounds = replay.get("rounds") or []
replay_ok = True
if replay_rounds:
    replay_ok = replay_rounds[-1].get("verify_exit_code") == 0
check(
    "MiniMax 实际参与",
    bool(call)
    and has_spec_in_prompt
    and has_file_block
    and diff_has_change
    and model_files_match
    and bool(model_name)
    and bool(rounds)
    and final_verified
    and replay_ok
    and (real_api or has_raw_response),
    f"模型 {model_name}；调用地址 {url or '（回放模式）'}；"
    f"真实 API 返回报文={has_raw_response}；投喂上下文含目标规格={has_spec_in_prompt}；"
    f"模型输出含文件块={has_file_block}；模型输出与修改后源码一致={model_files_match}；"
    f"共 {len(rounds)} 轮修正，末轮验证退出码={last_round.get('verify_exit_code')}"
    + (f"；回放产物末轮验证退出码={replay_rounds[-1].get('verify_exit_code')}" if replay_rounds else ""),
    [
        "evidence/minimax/minimax-call-T-001.json",
        "evidence/minimax/minimax-response-T-001.txt",
        "evidence/minimax/rounds-T-001.json",
        "evidence/diffs/T-001.diff",
    ],
)

# ------------------------------------------------------- 3. 上下文正确
ctx = load_json(EV / "context" / "context-T-001.json") or {}
required = load_json(ROOT / "examples" / "required_sources.json") or {}
spec_ids = {item["spec_id"] for item in ctx.get("specs", [])}
symbols = {item["symbol"] for item in ctx.get("code", [])}
test_paths = {item["path"] for item in ctx.get("tests", [])}
missing_specs = [s for s in required.get("spec_ids", []) if s not in spec_ids]
missing_symbols = [s for s in required.get("symbols", []) if s not in symbols]
missing_tests = [t for t in required.get("test_paths", []) if t not in test_paths]
ctx_updated = load_json(EV / "context" / "context-T-001-after-spec-update.json") or {}
updated_specs = {item["spec_id"] for item in ctx_updated.get("specs", [])}
updated_content = "\n".join(item["content"] for item in ctx_updated.get("specs", []))
ctx_resumed = load_json(EV / "context" / "context-T-001-with-state.json") or {}
updated_required = load_json(ROOT / "examples" / "required_sources_after_spec_update.json") or {}
source_failures = []
for stage, context, snapshot, requirements, overrides in (
    ("初始", ctx, "before", required, None),
    ("恢复", ctx_resumed, "after", required, None),
    (
        "规格更新", ctx_updated, "after", updated_required,
        {"specs/SPEC-order-query.md": ROOT / "examples/spec-update/SPEC-order-query.updated.md"},
    ),
):
    try:
        failures = check_required(context, requirements)
        failures += source_errors(context, EV / "snapshots" / snapshot, spec_overrides=overrides)
    except (KeyError, OSError, ValueError, SyntaxError) as exc:
        failures = [str(exc)]
    source_failures.extend(f"{stage}：{failure}" for failure in failures)
check(
    "上下文正确",
    not source_failures and "SPEC-Q-006" in updated_specs,
    f"必需规格缺失 {missing_specs}；必需符号缺失 {missing_symbols}；必需测试缺失 {missing_tests}；"
    f"规格更新后新增的 SPEC-Q-006 已进入上下文={'SPEC-Q-006' in updated_specs}；"
    f"三阶段来源内容/行号校验错误={source_failures}",
    [
        "evidence/context/context-T-001.json",
        "evidence/context/context-T-001-after-spec-update.json",
        "evidence/context/context-T-001-with-state.json",
        "evidence/snapshots/before/",
        "evidence/snapshots/after/",
        "examples/required_sources.json",
    ],
)

# --------------------------------------------------- 4. 数据库实际参与
statements = ctx.get("db", {}).get("statements", [])
select_statements = [s for s in statements if s.strip().upper().startswith("SELECT")]
counts = ctx.get("counts", {})
import_log = read_log("01-seekdb-import.log")
has_match = any("MATCH(content) AGAINST(" in s for s in select_statements)
has_vector = any("l2_distance(" in s for s in select_statements)
check(
    "数据库实际参与",
    bool(select_statements) and has_match and has_vector and counts.get("specs", 0) > 0,
    f"seekdb 索引中规格 {counts.get('specs')} 条 / 代码 {counts.get('code')} 条 / 测试 {counts.get('tests')} 条；"
    f"上下文组装执行了 {len(select_statements)} 条 SELECT（全文 IK={has_match}，向量 HNSW={has_vector}）",
    ["evidence/logs/01-seekdb-import.log", "evidence/logs/02-context.log"],
)

# ------------------------------------------------------ 5. 状态能够复用
state_log = read_log("08-state-show-after-restart.log")
with_state = load_json(EV / "context" / "context-T-001-with-state.json") or {}
state = with_state.get("state") or {}
has_validation = bool(state.get("validation"))
markdown = with_state.get("markdown", "")
state_in_context = "已完成事项" in markdown and "已有验证结果" in markdown
check(
    "状态能够复用",
    "命中" in state_log and has_validation and bool(state.get("done")) and state_in_context,
    f"新进程读取任务状态命中={'命中' in state_log}；"
    f"复用后的上下文带出已完成事项 {len(state.get('done') or [])} 条、"
    f"验证结果 {len(state.get('validation') or [])} 条；"
    f"上下文中出现已完成事项与已有验证结果={state_in_context}",
    [
        "evidence/logs/08-state-show-after-restart.log",
        "evidence/context/context-T-001-with-state.json",
    ],
)

# ------------------------------------------------------ 6. 代码修改有效
before = read_log("03-tests-before.log")
after = read_log("06-tests-after.log")
reg_before = read_log("03b-tests-before-regression.log")
reg_after = read_log("06b-tests-after-regression.log")
before_failed = "6 failed" in before
before_is_functional = "TypeError" in before and "got an unexpected keyword argument 'channel'" in before
before_no_env_error = "ModuleNotFoundError" not in before and "ImportError" not in before and "ERROR" not in before
after_passed = "6 passed" in after
reg_ok = "14 passed" in reg_before and "14 passed" in reg_after
before_root = EV / "snapshots/before"
after_root = EV / "snapshots/after"
before_tests = {p.relative_to(before_root) for p in (before_root / "tests").rglob("*.py")}
after_tests = {p.relative_to(after_root) for p in (after_root / "tests").rglob("*.py")}
tests_unchanged = bool(before_tests) and before_tests == after_tests and all(
    (before_root / relative).read_bytes() == (after_root / relative).read_bytes()
    == (ROOT / "business" / relative).read_bytes()
    for relative in before_tests
)
expected_diff = "".join(
    render_diff(
        relative.as_posix(), (before_root / relative).read_text(encoding="utf-8"),
        (after_root / relative).read_text(encoding="utf-8"),
    )
    for relative in sorted(p.relative_to(after_root) for p in (after_root / "src").rglob("*.py"))
    if (before_root / relative).is_file()
)
diff_matches = bool(diff_text) and diff_text == expected_diff
check(
    "代码修改有效",
    before_failed and before_is_functional and before_no_env_error and after_passed and reg_ok
    and tests_unchanged and diff_matches,
    f"修改前目标测试 6 条因 TypeError（目标行为未实现）失败={before_failed}，"
    f"非环境错误={before_no_env_error}；修改后 6 条全部通过={after_passed}；"
    f"相关回归测试修改前后均 14 条通过={reg_ok}；"
    f"测试内容前后一致={tests_unchanged}；diff 与前后源码一致={diff_matches}",
    [
        "evidence/logs/03-tests-before.log",
        "evidence/logs/06-tests-after.log",
        "evidence/logs/03b-tests-before-regression.log",
        "evidence/logs/06b-tests-after-regression.log",
    ],
)

passed = sum(1 for item in results if item["passed"])
report = {
    "total": len(results),
    "passed": passed,
    "failed": len(results) - passed,
    "items": results,
}
out = EV / "verify" / "verification-report.json"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\n通过 {passed}/{len(results)}，报告已写入 {out}")
sys.exit(0 if passed == len(results) else 1)
