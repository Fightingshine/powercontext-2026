"""CLI regression tests use the real embedded seekdb and saved model responses."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from sddctx.validation import source_errors

ROOT = Path(__file__).resolve().parents[1]
TASK = "订单列表查询需要支持按渠道（channel）筛选；渠道取值比较前要归一化；与状态、客户等筛选条件按 AND 组合。"
pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def seekdb_home(tmp_path_factory):
    if os.environ.get("RUN_SDDCTX_INTEGRATION") != "1":
        pytest.skip("设置 RUN_SDDCTX_INTEGRATION=1 运行真实 seekdb CLI 回归测试")
    return tmp_path_factory.mktemp("seekdb-cli")


@pytest.fixture
def cli(tmp_path, seekdb_home):
    project = tmp_path / "business"
    shutil.copytree(
        ROOT / "business",
        project,
        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"),
    )
    shutil.copytree(
        ROOT / "evidence/snapshots/before/src", project / "src", dirs_exist_ok=True
    )
    evidence = tmp_path / "evidence"
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "SDDCTX_HOME": str(seekdb_home),
        "SDDCTX_PROJECT_ROOT": str(project),
        "SDDCTX_EVIDENCE_DIR": str(evidence),
        "MINIMAX_API_KEY": "",
        "MINIMAX_BASE_URL": "",
    }

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "sddctx", *args],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    imported = run("import")
    assert imported.returncode == 0, imported.stderr
    return run, project, evidence


@pytest.mark.parametrize("verify", [False, True])
def test_successful_patch_refreshes_index_even_without_verification(cli, verify):
    run, project, _ = cli
    args = [
        "patch",
        "--task",
        TASK,
        "--task-id",
        "SUCCESS",
        "--apply",
        "--no-state",
        "--replay",
        str(ROOT / "evidence/minimax/minimax-call-T-001.json"),
    ]
    if verify:
        args += ["--verify-cmd", f'"{sys.executable}" -m pytest tests -q']
    patched = run(*args)
    assert patched.returncode == 0, patched.stderr
    resumed = run("context", "--task", TASK, "--no-state")
    assert resumed.returncode == 0, resumed.stderr
    context = json.loads(resumed.stdout)
    assert source_errors(context, project) == []
    code = next(
        item
        for item in context["code"]
        if item["symbol"] == "OrderRepository.list_orders"
    )
    assert "channel: str | None = None" in code["content"]
    assert "order.channel.value" not in code["content"]


def test_failed_verification_returns_error_and_keeps_current_index(cli):
    run, project, evidence = cli
    record = next((ROOT / "evidence/minimax").glob("minimax-T-001-round1-*.json"))
    patched = run(
        "patch",
        "--task",
        TASK,
        "--task-id",
        "FAILURE",
        "--apply",
        "--no-state",
        "--replay",
        str(record),
        "--verify-cmd",
        f'"{sys.executable}" -m pytest tests -q',
    )
    assert patched.returncode == 1
    rounds = json.loads((evidence / "minimax/rounds-FAILURE.replay.json").read_text())
    assert rounds[-1]["verify_exit_code"] == 1
    assert "5 failed, 15 passed" in rounds[-1]["verify_output_tail"]
    resumed = run("context", "--task", TASK, "--no-state")
    assert resumed.returncode == 0, resumed.stderr
    assert source_errors(json.loads(resumed.stdout), project) == []


def test_context_refuses_code_changed_without_reimport(cli, tmp_path):
    run, project, _ = cli
    path = project / "src/orderhub/repository.py"
    path.write_text(
        path.read_text().replace("按状态与客户筛选订单", "本地变更后的函数")
    )
    output = tmp_path / "stale-context.json"
    result = run("context", "--task", TASK, "--no-state", "--out", str(output))
    assert result.returncode == 1
    assert "索引来源已过时" in result.stderr
    assert not output.exists()


def test_apply_refreshes_index(cli):
    run, project, _ = cli
    applied = run(
        "apply", "--response", str(ROOT / "evidence/minimax/minimax-call-T-001.json")
    )
    assert applied.returncode == 0, applied.stderr
    resumed = run("context", "--task", TASK, "--no-state")
    assert resumed.returncode == 0, resumed.stderr
    assert source_errors(json.loads(resumed.stdout), project) == []
