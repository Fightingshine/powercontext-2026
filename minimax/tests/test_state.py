import asyncio
import json
import os
import subprocess
import sys

import pytest

from sdd_context.state import task_state, validate_record

RECORD = {"done": ["资料已导入"], "todo": ["等待 MiniMax 实际修改代码"], "verification": []}


def test_initial_state_and_latest_update_survive_reopening_runtime(tmp_path):
    assert asyncio.run(task_state(tmp_path, "project-a", "task-a"))["state"] is None
    saved = asyncio.run(task_state(tmp_path, "project-a", "task-a", RECORD))
    assert saved["state"] == RECORD
    assert saved["citation"] is not None
    latest = {"done": ["目标测试已验证"], "todo": [], "verification": []}
    asyncio.run(task_state(tmp_path, "project-a", "task-a", latest))
    assert asyncio.run(task_state(tmp_path, "project-a", "task-a"))["state"] == latest


def test_project_and_task_states_are_isolated(tmp_path):
    asyncio.run(task_state(tmp_path, "project-a", "task-a", RECORD))
    assert asyncio.run(task_state(tmp_path, "project-b", "task-a"))["state"] is None
    assert asyncio.run(task_state(tmp_path, "project-a", "task-b"))["state"] is None


def test_real_process_restart_reads_powercontext_state(project, tmp_path):
    record_path = tmp_path / "record.json"
    record_path.write_text(json.dumps(RECORD, ensure_ascii=False))
    common = ["--project", str(project), "--state-dir", str(tmp_path / "state"), "--task-id", "restart"]
    saved = subprocess.run(
        [sys.executable, "-m", "sdd_context.cli", "state-save", *common, "--record", str(record_path)],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    read = subprocess.run(
        [sys.executable, "-m", "sdd_context.cli", "state-read", *common],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    first, second = json.loads(saved.stdout), json.loads(read.stdout)
    assert first["process_id"] != second["process_id"] != os.getpid()
    assert first["state"] == second["state"] == RECORD
    assert first["citation"] == second["citation"]


@pytest.mark.parametrize(
    "record",
    [
        {},
        {"done": "all", "todo": [], "verification": []},
        {"done": [], "todo": [], "verification": [{"exit_code": 0}]},
        {"done": [], "todo": [], "verification": [{"command": ["pytest"], "exit_code": True, "code_sha256": "a" * 64}]},
    ],
)
def test_invalid_status_record_rejected(record):
    with pytest.raises(ValueError):
        validate_record(record)
