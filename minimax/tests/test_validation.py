import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.build_task_state import build_state
from sddctx.importer import collect_project_chunks
from sddctx.validation import source_errors

ROOT = Path(__file__).resolve().parents[1]


def test_recovered_context_rejects_previous_round_code():
    context = json.loads(
        (ROOT / "evidence/context/context-T-001-with-state.json").read_text()
    )
    baseline = next(
        chunk
        for chunk in collect_project_chunks(ROOT / "evidence/snapshots/before")
        if chunk["symbol"] == "OrderRepository.list_orders"
    )
    item = next(
        item for item in context["code"] if item["symbol"] == baseline["symbol"]
    )
    item.update({key: baseline[key] for key in ("content", "start_line", "end_line")})
    assert any(
        "OrderRepository.list_orders" in error
        for error in source_errors(context, ROOT / "evidence/snapshots/after")
    )


@pytest.mark.parametrize("stage", ["with-state", "after-spec-update"])
def test_submission_checker_rejects_stale_or_fabricated_sources(tmp_path, stage):
    delivery = tmp_path / "delivery"
    shutil.copytree(
        ROOT,
        delivery,
        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", ".venv"),
    )
    path = delivery / f"evidence/context/context-T-001-{stage}.json"
    context = json.loads(path.read_text())
    item = context["code"][0] if stage == "with-state" else context["specs"][0]
    item["content"] += "\n不存在于来源的内容"
    path.write_text(json.dumps(context))
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/verify_submission.py"),
            "--root",
            str(delivery),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    report = json.loads(
        (delivery / "evidence/verify/verification-report.json").read_text()
    )
    assert result.returncode == 1
    assert not next(item for item in report["items"] if item["item"] == "上下文正确")[
        "passed"
    ]


def test_final_state_records_actual_failure_and_success(tmp_path):
    for step, code, summary in (
        ("01-seekdb-import", 0, ""),
        ("02-context", 0, ""),
        ("05-minimax-patch", 1, "5 failed, 15 passed"),
        ("06-tests-after", 1, "5 failed, 1 passed"),
        ("06b-tests-after-regression", 0, "14 passed"),
    ):
        (tmp_path / f"{step}.log").write_text(
            f"### 命令: python -m pytest {step}\n{summary}\nEXIT_CODE={code}\n"
        )
    state = build_state({"task_id": "T-001", "done": ["不应沿用的成功声明"]}, tmp_path)
    assert state["validation"][0]["exit_code"] == 1
    assert state["validation"][0]["result"] == "5 failed, 1 passed"
    assert state["validation"][1]["result"] == "14 passed"
    assert "目标功能测试通过" not in state["done"]
    assert "相关回归测试通过" in state["done"]
    assert any("05-minimax-patch" in item for item in state["todo"])


def test_wrapper_returns_nonzero_when_steps_fail(tmp_path):
    delivery = tmp_path / "delivery"
    shutil.copytree(
        ROOT,
        delivery,
        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", ".venv"),
    )
    result = subprocess.run(
        ["bash", "scripts/run_validation.sh"],
        cwd=delivery,
        env={
            **os.environ,
            "PYTHON_BIN": shutil.which("false"),
            "SDDCTX_HOME": str(tmp_path / "home"),
            "POWERCONTEXT_URL": "http://127.0.0.1:1",
            "MINIMAX_API_KEY": "",
            "MINIMAX_BASE_URL": "",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode != 0
    assert "不符" in result.stdout
    assert "与期望不符的步骤数: 0" not in result.stdout
