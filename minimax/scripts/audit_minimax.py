"""Check the saved request -> response -> tested code evidence without a key or API call."""

from __future__ import annotations

import argparse
import difflib
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from sdd_context.minimax import extract_code, validate_candidate
from sdd_context.project import digest, json_text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from verify_sample import sha, snapshot_sha  # noqa: E402


def audit(directory: Path) -> dict:
    directory = directory.resolve()
    response = json.loads((directory / "model/response.json").read_text(encoding="utf-8"))
    request = json.loads((directory / "model/request.json").read_text(encoding="utf-8"))
    context = json.loads((directory / "05-model-context.stdout.json").read_text(encoding="utf-8"))
    provenance = json.loads((directory / "provenance.json").read_text(encoding="utf-8"))
    summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    code = extract_code(response)
    expected_request = "Implement this task from its current context:\n" + json_text(context)
    if request["messages"] != [{"role": "user", "content": expected_request}]:
        raise ValueError("模型请求与数据库上下文不一致")
    if digest(json_text(request).encode()) != response["request_sha256"] or (
        response["request_sha256"] != provenance["request_sha256"]
    ):
        raise ValueError("请求哈希不一致")
    if request["model"] != response["requested_model"] or response["response_id"] != provenance["response_id"]:
        raise ValueError("响应身份与来源记录不一致")
    if not response["thinking_omitted"] or any(block["type"] != "text" for block in response["content"]):
        raise ValueError("交付响应包含不应保存的内容块")
    if digest(response["content"][0]["text"].encode()) != provenance["response_text_sha256"]:
        raise ValueError("模型原始文本哈希不一致")
    candidate = directory / "model/service.py"
    before, after = directory / "verification/before", directory / "verification/after"
    hashes = {
        digest(code.encode()),
        sha(candidate),
        sha(after / "ticket_app/service.py"),
        provenance["candidate_sha256"],
        provenance["tested_service_sha256"],
    }
    if len(hashes) != 1 or provenance["human_code_edits"] is not False:
        raise ValueError("模型代码、保存文件或被测试代码不一致")
    validate_candidate(code, (before / "ticket_app/service.py").read_text(encoding="utf-8"))
    for source in context["sources"]:
        if sha(before / source["path"]) != source["source_sha256"]:
            raise ValueError("实际测试的初始工程与模型看到的来源不一致")
    for path in (before / "tests").glob("*.py"):
        if sha(path) != sha(after / path.relative_to(before)):
            raise ValueError("修改前后测试有变化")
    if sha(before / "data/tickets.json") != sha(after / "data/tickets.json"):
        raise ValueError("修改前后初始数据有变化")
    for label in ("before-target", "before-regression", "after-target", "after-regression"):
        folder = directory / "verification/logs" / label
        result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
        tree = ET.parse(folder / "junit.xml")
        actual = {
            "cases": len(tree.findall(".//testcase")),
            "failures": len(tree.findall(".//failure")),
            "errors": len(tree.findall(".//error")),
            "skipped": len(tree.findall(".//skipped")),
        }
        if any(actual[key] != result[key] for key in actual):
            raise ValueError("JUnit 与测试结果记录不一致")
        workspace = before if label.startswith("before") else after
        test_file = "test_target.py" if label.endswith("target") else "test_regression.py"
        if result["code_sha256"] != snapshot_sha(workspace / "ticket_app") or (
            result["test_sha256"] != sha(workspace / "tests" / test_file)
        ):
            raise ValueError("日志对应的代码或测试哈希不一致")
        if result["exit_code"] != (1 if label == "before-target" else 0) or result["errors"] or result["skipped"]:
            raise ValueError("测试退出状态不符合验收条件")
    diff = "".join(
        difflib.unified_diff(
            (before / "ticket_app/service.py").read_text(encoding="utf-8").splitlines(keepends=True),
            (after / "ticket_app/service.py").read_text(encoding="utf-8").splitlines(keepends=True),
            fromfile="before/ticket_app/service.py",
            tofile="after/ticket_app/service.py",
        )
    )
    if diff != (directory / "verification/code.diff").read_text(encoding="utf-8"):
        raise ValueError("代码差异文件不一致")
    if not summary["passed"] or not summary["minimax_used"] or not summary["state_reuse_passed"]:
        raise ValueError("最终记录未通过")
    return {
        "passed": True,
        "response_id": response["response_id"],
        "model": response["response_model"],
        "code_sha256": sha(candidate),
        "network_requests": 0,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.directory), ensure_ascii=False))
