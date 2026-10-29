"""Generate the real MiniMax change, run the fixed tests, and resume its state.

This command makes one billable model request. It never reads the reference
implementation and never retries a request automatically.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import uuid
from pathlib import Path

from sdd_context.minimax import (
    MiniMaxConfig,
    ModelExecutionError,
    extract_code,
    generate,
    generation_payload,
    validate_candidate,
)
from sdd_context.project import digest, json_text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from verify_context import run_cli  # noqa: E402
from verify_sample import run_tests, sha, verify  # noqa: E402


def run(output: Path, config: MiniMaxConfig, *, resume_generated: bool = False) -> dict:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=resume_generated)
    project = output / "project"
    if not resume_generated:
        shutil.copytree(ROOT / "sample/project", project, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        manifest = json.loads((project / "project.json").read_text(encoding="utf-8"))
        manifest["project_id"] = f"minimax-live-{uuid.uuid4().hex}"
        (project / "project.json").write_text(json_text(manifest) + "\n", encoding="utf-8")
    task = json.loads((project / "task.json").read_text(encoding="utf-8"))
    project_args = ["--project", str(project)]
    state_args = [*project_args, "--task-id", task["task_id"], "--state-dir", str(output / "state")]
    context_args = [*project_args, "--task", str(project / "task.json"), "--state-dir", str(output / "state")]
    if not resume_generated:
        run_cli(["init-db"], output, "01-init-db")
        imported = run_cli(["import", *project_args], output, "02-import")
        empty = run_cli(["state-read", *state_args], output, "03-initial-state")
        if empty["state"] is not None:
            raise RuntimeError("真实验证必须从空任务状态开始")
        baseline_result = run_tests(project, "test_target.py", output / "baseline-before-generation")
        if not (
            baseline_result["exit_code"] == 1 and baseline_result["failures"] == 7 and baseline_result["errors"] == 0
        ):
            raise RuntimeError("原始目标测试没有呈现预期的功能失败；不调用模型")
        pre_record = {
            "done": ["工程资料已实际导入 seekdb", "目标测试证实原始代码尚不支持多状态筛选"],
            "todo": ["由 MiniMax 修改 service.py 并验证同一套目标和回归测试"],
            "verification": [{key: baseline_result[key] for key in ("command", "exit_code", "code_sha256")}],
        }
        pre_path = output / "before-record.json"
        pre_path.write_text(json_text(pre_record) + "\n", encoding="utf-8")
        run_cli(["state-save", *state_args, "--record", str(pre_path)], output, "04-before-state")
        context = run_cli(["context", *context_args], output, "05-model-context")
    else:
        imported = json.loads((output / "02-import.stdout.json").read_text(encoding="utf-8"))
        context = json.loads((output / "05-model-context.stdout.json").read_text(encoding="utf-8"))
    required = json.loads((ROOT / "sample/expected_context.json").read_text(encoding="utf-8"))
    for prefix in required["required_spec_symbols"]:
        if not any(item["kind"] == "spec" and item["symbol"].startswith(prefix) for item in context["sources"]):
            raise RuntimeError("真实请求缺少必要规格；不调用模型")
    for kind in ("code", "test"):
        paths = {item["path"] for item in context["sources"] if item["kind"] == kind}
        if not set(required[f"required_{kind}_paths"]) <= paths:
            raise RuntimeError("真实请求缺少必要代码或测试；不调用模型")
    source_before = (project / "ticket_app/service.py").read_text(encoding="utf-8")
    if not resume_generated:
        print("真实数据库上下文已就绪；正在进行一次 MiniMax 代码修改请求。", flush=True)
        generated = generate(context, config, output / "model")
    else:
        request = json.loads((output / "model/request.json").read_text(encoding="utf-8"))
        response = json.loads((output / "model/response.json").read_text(encoding="utf-8"))
        if (
            request != generation_payload(context, config)
            or digest(json_text(request).encode()) != response["request_sha256"]
        ):
            raise RuntimeError("保存的请求与上下文不一致，不能恢复生成结果")
        if response["endpoint"] != config.base_url + "/v1/messages" or response["requested_model"] != config.model:
            raise RuntimeError("保存的响应模型或地址与配置不符")
        if config.api_key in json_text(response):
            raise ModelExecutionError("保存的响应包含密钥，未执行")
        code = extract_code(response)
        generated = {"code": code, "record": response, "code_sha256": digest(code.encode())}
        print("正在验证已保存的真实 MiniMax 响应，不发起新的模型请求。", flush=True)
    validate_candidate(generated["code"], source_before)
    candidate = output / "model/service.py"
    candidate.write_text(generated["code"], encoding="utf-8")
    if sha(candidate) != generated["code_sha256"]:
        raise RuntimeError("候选代码与 MiniMax 返回的代码不一致")
    print("MiniMax 已返回代码；正在执行固定目标测试与回归测试。", flush=True)
    verified = verify(output / "verification", candidate)
    response_text = generated["record"]["content"][0]["text"]
    provenance = {
        "provider": "MiniMax",
        "model": generated["record"]["response_model"],
        "response_id": generated["record"]["response_id"],
        "request_sha256": generated["record"]["request_sha256"],
        "response_text_sha256": digest(response_text.encode()),
        "candidate_sha256": sha(candidate),
        "tested_service_sha256": sha(output / "verification/after/ticket_app/service.py"),
        "normalization": "optional_single_markdown_fence_and_final_newline_only",
        "human_code_edits": False,
    }
    if provenance["candidate_sha256"] != provenance["tested_service_sha256"]:
        raise RuntimeError("被测试代码与 MiniMax 产物不一致")
    (output / "provenance.json").write_text(
        json.dumps(provenance, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    summary = {
        "passed": verified["passed"],
        "minimax_used": True,
        "candidate_provenance": "minimax_api",
        "provenance": provenance,
        "usage": generated["record"]["usage"],
        "tests_unchanged": verified["tests_unchanged"],
        "before_target": {key: verified["before_target"][key] for key in ("cases", "failures", "errors", "exit_code")},
        "after_target": {key: verified["after_target"][key] for key in ("cases", "failures", "errors", "exit_code")},
        "after_regression": {
            key: verified["after_regression"][key] for key in ("cases", "failures", "errors", "exit_code")
        },
        "initial_generation": imported["generation"],
        "official_score": None,
    }
    if not verified["passed"]:
        (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        raise ModelExecutionError("MiniMax 返回的真实代码未通过固定测试；已保留产物和失败日志，没有人工修补")
    shutil.copyfile(candidate, project / "ticket_app/service.py")
    updated = run_cli(["import", *project_args], output, "06-import-generated-code")
    record = {
        "done": [
            f"MiniMax 实际完成代码修改，响应标识 {generated['record']['response_id']}",
            "同一套目标测试修改前 7 失败，MiniMax 修改后 16/16 通过",
            "修改前后相关回归测试均 14/14 通过；测试与数据未改动",
        ],
        "todo": ["队长审阅固定版本及交付材料，按授权决定推送和正式提测"],
        "verification": [
            {key: verified[name][key] for key in ("command", "exit_code", "code_sha256")}
            for name in ("before_target", "after_target", "after_regression")
        ],
    }
    record_path = output / "verified-record.json"
    record_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    saved = run_cli(["state-save", *state_args, "--record", str(record_path)], output, "07-save-verified-state")
    read = run_cli(["state-read", *state_args], output, "08-fresh-process-state")
    resumed = run_cli(["context", *context_args], output, "09-resumed-context")
    ids = [saved["process_id"], read["process_id"], resumed["task_state"]["process_id"]]
    if len(set(ids)) != 3 or not (saved["state"] == read["state"] == resumed["task_state"]["state"] == record):
        raise RuntimeError("真实模型测试结果的 PowerContext 状态复用失败")
    if resumed["next_actions"] != record["todo"]:
        raise RuntimeError("恢复的状态未参与下一次上下文")
    applied = next(item for item in resumed["sources"] if item["path"] == "ticket_app/service.py")
    if applied["source_sha256"] != provenance["candidate_sha256"]:
        raise RuntimeError("恢复后的上下文没有包含实际生成并验证的代码")
    summary.update(
        updated_generation=updated["generation"],
        state_process_ids=ids,
        state_reuse_passed=True,
        state_citation=read["citation"],
        next_actions=resumed["next_actions"],
    )
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / ".env.minimax")
    parser.add_argument("--resume-generated", action="store_true", help="校验并继续已有真实响应，不调用模型")
    parser.add_argument("--output", type=Path, default=ROOT / ".runtime" / f"minimax-live-{uuid.uuid4().hex[:12]}")
    args = parser.parse_args()
    try:
        config = MiniMaxConfig.from_file(args.config)
        result = run(args.output, config, resume_generated=args.resume_generated)
    except (ValueError, ModelExecutionError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "passed": result["passed"],
                "minimax_used": True,
                "model": result["provenance"]["model"],
                "output": str(args.output),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
