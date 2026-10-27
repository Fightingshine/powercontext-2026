"""Reproduce import, source selection, genuine process restart and spec refresh."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from verify_sample import sha, verify  # noqa: E402


def run_cli(arguments: list[str], output: Path, name: str, *, expect_code: int = 0) -> dict:
    command = [sys.executable, "-m", "sdd_context.cli", "--env-file", str(ROOT / ".env"), *arguments]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
    (output / f"{name}.stdout.json").write_text(result.stdout, encoding="utf-8")
    (output / f"{name}.stderr.txt").write_text(result.stderr, encoding="utf-8")
    (output / f"{name}.execution.json").write_text(
        json.dumps(
            {
                "command": command,
                "exit_code": result.returncode,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    if result.returncode != expect_code:
        raise RuntimeError(f"{name} 退出码不符合预期；见 {output / f'{name}.stderr.txt'}")
    return json.loads(result.stdout) if result.stdout.strip() else {}


def verify_context(output: Path) -> dict:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    project = output / "project"
    shutil.copytree(ROOT / "sample/project", project, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    manifest = json.loads((project / "project.json").read_text(encoding="utf-8"))
    manifest["project_id"] = f"demo-{uuid.uuid4().hex}"
    (project / "project.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    task = json.loads((project / "task.json").read_text(encoding="utf-8"))
    common = ["--project", str(project)]
    context_args = [*common, "--task", str(project / "task.json"), "--state-dir", str(output / "state")]
    state_args = [*common, "--task-id", task["task_id"], "--state-dir", str(output / "state")]
    database = run_cli(["init-db"], output, "01-database")
    imported = run_cli(["import", *common], output, "02-import")
    initial = run_cli(["context", *context_args], output, "03-initial-context")
    expected = json.loads((ROOT / "sample/expected_context.json").read_text(encoding="utf-8"))
    for symbol in expected["required_spec_symbols"]:
        if not any(item["kind"] == "spec" and item["symbol"].startswith(symbol) for item in initial["sources"]):
            raise RuntimeError(f"上下文缺少必要规格：{symbol}")
    for kind in ("code", "test"):
        if not set(expected[f"required_{kind}_paths"]) <= {
            item["path"] for item in initial["sources"] if item["kind"] == kind
        }:
            raise RuntimeError(f"上下文缺少必要 {kind} 来源")
    if initial["task_state"]["state"] is not None:
        raise RuntimeError("示例未从空状态开始")
    sample = verify(output / "sample-tests")
    if not sample["passed"]:
        raise RuntimeError("样例前后验证未通过")
    observed = sample["before_target"]
    record = {
        "done": ["规格、代码和测试已导入 seekdb", "目标测试已证实单状态基线缺少多状态功能"],
        "todo": ["配置 MiniMax，将当前上下文交给模型并获得实际 service.py 修改", "用同一套测试验证 MiniMax 产物"],
        "verification": [{key: observed[key] for key in ("command", "exit_code", "code_sha256")}],
    }
    record_path = output / "observed-record.json"
    record_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    saved = run_cli(["state-save", *state_args, "--record", str(record_path)], output, "04-save-state")
    read = run_cli(["state-read", *state_args], output, "05-fresh-process-state")
    resumed = run_cli(["context", *context_args], output, "06-resumed-context")
    if not (saved["state"] == read["state"] == resumed["task_state"]["state"] == record):
        raise RuntimeError("PowerContext 状态复用未通过")
    if len({saved["process_id"], read["process_id"], resumed["task_state"]["process_id"]}) != 3:
        raise RuntimeError("未使用独立进程验证重启")
    if resumed["next_actions"] != record["todo"]:
        raise RuntimeError("恢复后的状态没有参与后续上下文")
    shutil.copyfile(ROOT / "sample/spec_update/tickets.md", project / "specs/tickets.md")
    run_cli(["context", *context_args], output, "07-stale-spec-rejected", expect_code=2)
    stale_error = json.loads((output / "07-stale-spec-rejected.stderr.txt").read_text(encoding="utf-8"))
    if "重新 import" not in stale_error["error"]:
        raise RuntimeError("失败原因不是未重新导入规格")
    updated = run_cli(["import", *common], output, "08-reimport")
    refreshed = run_cli(["context", *context_args], output, "09-updated-context")
    specs = "\n".join(item["content"] for item in refreshed["sources"] if item["kind"] == "spec")
    if expected["spec_update_expected_text"] not in specs or expected["spec_update_forbidden_old_text"] in specs:
        raise RuntimeError("规格变更没有生效")
    if imported["generation"] == updated["generation"]:
        raise RuntimeError("规格更新没有产生新快照")
    files = {}
    for directory in ("src", "scripts", "tests", "sample"):
        for path in sorted((ROOT / directory).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and ".pytest_cache" not in path.parts:
                files[str(path.relative_to(ROOT))] = sha(path)
    report = {
        "passed": True,
        "database": database,
        "module_source_sha256": files,
        "initial_generation": imported["generation"],
        "updated_generation": updated["generation"],
        "source_counts": initial["retrieval"]["selected_by_kind"],
        "state_process_ids": [saved["process_id"], read["process_id"], resumed["task_state"]["process_id"]],
        "state_citation": read["citation"],
        "spec_refresh_passed": True,
        "sample_tests_passed": sample["passed"],
        "candidate_provenance": sample["candidate_provenance"],
        "minimax_status": "pending_credentials_and_real_generation",
        "official_score": None,
    }
    (output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / ".runtime" / f"context-{uuid.uuid4().hex[:12]}")
    args = parser.parse_args()
    report = verify_context(args.output)
    print(
        json.dumps(
            {"passed": report["passed"], "output": str(args.output), "minimax_status": report["minimax_status"]},
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
