"""Run unchanged target/regression tests against the baseline and a candidate.

Without --candidate this checks a handwritten reference, never a model result.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot_sha(root: Path) -> str:
    content = [(str(path.relative_to(root)), sha(path)) for path in sorted(root.rglob("*.py"))]
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def run_tests(workspace: Path, test_file: str, directory: Path) -> dict:
    directory.mkdir(parents=True)
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "--import-mode=importlib",
        f"--rootdir={workspace}",
        f"--junitxml={directory / 'junit.xml'}",
        f"tests/{test_file}",
    ]
    result = subprocess.run(
        command,
        cwd=workspace,
        text=True,
        capture_output=True,
        timeout=60,
        env={
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(workspace),
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        },
    )
    (directory / "stdout.txt").write_text(result.stdout, encoding="utf-8")
    (directory / "stderr.txt").write_text(result.stderr, encoding="utf-8")
    tree = ET.parse(directory / "junit.xml")
    cases = tree.findall(".//testcase")
    report = {
        "command": command,
        "cwd": str(workspace),
        "exit_code": result.returncode,
        "code_sha256": snapshot_sha(workspace / "ticket_app"),
        "test_sha256": sha(workspace / "tests" / test_file),
        "cases": len(cases),
        "failures": len(tree.findall(".//failure")),
        "errors": len(tree.findall(".//error")),
        "skipped": len(tree.findall(".//skipped")),
        "test_ids": [f"{case.get('classname')}::{case.get('name')}" for case in cases],
    }
    (directory / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def verify(output: Path, candidate: Path | None = None) -> dict:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    before, after = output / "before", output / "after"
    shutil.copytree(ROOT / "sample/project", before, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    shutil.copytree(before, after)
    candidate = candidate.resolve() if candidate else ROOT / "sample/reference_after/service.py"
    shutil.copyfile(candidate, after / "ticket_app/service.py")
    before_target = run_tests(before, "test_target.py", output / "logs/before-target")
    before_regression = run_tests(before, "test_regression.py", output / "logs/before-regression")
    after_target = run_tests(after, "test_target.py", output / "logs/after-target")
    after_regression = run_tests(after, "test_regression.py", output / "logs/after-regression")
    diff = "".join(
        difflib.unified_diff(
            (before / "ticket_app/service.py").read_text(encoding="utf-8").splitlines(keepends=True),
            (after / "ticket_app/service.py").read_text(encoding="utf-8").splitlines(keepends=True),
            fromfile="before/ticket_app/service.py",
            tofile="after/ticket_app/service.py",
        )
    )
    (output / "code.diff").write_text(diff, encoding="utf-8")
    unchanged_tests = all(
        sha(path) == sha(after / path.relative_to(before)) for path in (before / "tests").glob("*.py")
    )
    passed = (
        before_target["exit_code"] == 1
        and before_target["failures"] > 0
        and before_target["errors"] == 0
        and before_target["skipped"] == 0
        and before_target["cases"] == after_target["cases"] > 0
        and before_target["test_ids"] == after_target["test_ids"]
        and before_regression["test_ids"] == after_regression["test_ids"]
        and all(
            item["exit_code"] == 0 and item["cases"] > 0 and item["skipped"] == 0
            for item in (
                before_regression,
                after_target,
                after_regression,
            )
        )
        and unchanged_tests
    )
    report = {
        "passed": passed,
        "candidate_provenance": "handwritten_reference"
        if candidate == (ROOT / "sample/reference_after/service.py")
        else "external_candidate_unverified",
        "minimax_used": False,
        "tests_unchanged": unchanged_tests,
        "before_target": before_target,
        "before_regression": before_regression,
        "after_target": after_target,
        "after_regression": after_regression,
    }
    (output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, help="待验证的 service.py；不会被自动标记为 MiniMax 产物")
    parser.add_argument("--output", type=Path, default=ROOT / ".runtime" / f"sample-{uuid.uuid4().hex[:12]}")
    args = parser.parse_args()
    report = verify(args.output, args.candidate)
    print(
        json.dumps(
            {
                "passed": report["passed"],
                "output": str(args.output),
                "candidate_provenance": report["candidate_provenance"],
                "minimax_used": False,
            },
            ensure_ascii=False,
        )
    )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
