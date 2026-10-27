import json
import os
import shutil
import uuid
from pathlib import Path

import pytest

from sdd_context.cli import load_environment
from sdd_context.store import DatabaseConfig, SeekDBStore

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def project(tmp_path):
    destination = tmp_path / "project"
    shutil.copytree(ROOT / "sample/project", destination, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    manifest = json.loads((destination / "project.json").read_text())
    manifest["project_id"] = f"test-{uuid.uuid4().hex}"
    (destination / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
    return destination


@pytest.fixture(scope="session")
def store():
    if os.environ.get("RUN_SEEKDB_TESTS") != "1":
        pytest.skip("设置 RUN_SEEKDB_TESTS=1 并启动独立 seekdb 以运行真实数据库集成测试")
    load_environment(ROOT / ".env")
    result = SeekDBStore(DatabaseConfig.from_env())
    result.initialize()
    return result
