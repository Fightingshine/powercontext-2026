import asyncio
import json
import shutil
from pathlib import Path

import pytest

from sdd_context.context import prepare_context
from sdd_context.project import load_project
from sdd_context.state import task_state

pytestmark = pytest.mark.integration


def task(project):
    return json.loads((project / "task.json").read_text())


def test_database_queries_build_context_from_real_sources(store, project, tmp_path):
    store.import_project(load_project(project))
    context = prepare_context(store, project, task(project), tmp_path / "state")
    assert {item["kind"] for item in context["sources"]} == {"spec", "code", "test"}
    assert {item["path"] for item in context["sources"]} >= {
        "ticket_app/service.py",
        "tests/test_target.py",
        "tests/test_regression.py",
        "specs/tickets.md",
    }
    assert context["retrieval"]["backend"] == "seekdb"
    assert context["retrieval"]["matched_candidates"] >= len(context["sources"])
    assert context["task_state"]["state"] is None
    assert context["model_execution"]["status"] == "not_called"


def test_updated_spec_requires_reimport_and_replaces_old_contents(store, project, tmp_path):
    store.import_project(load_project(project))
    before = prepare_context(store, project, task(project), tmp_path / "state")
    replacement = Path(__file__).resolve().parent.parent / "sample/spec_update/tickets.md"
    (project / "specs/tickets.md").write_bytes(replacement.read_bytes())
    with pytest.raises(ValueError, match="重新 import"):
        prepare_context(store, project, task(project), tmp_path / "state")
    store.import_project(load_project(project))
    after = prepare_context(store, project, task(project), tmp_path / "state")
    spec = next(item for item in after["sources"] if item["symbol"].startswith("TICKET-3"))
    assert "新的最大 limit 为 50" in spec["content"]
    assert "0—100" not in spec["content"]
    assert before["generation"] != after["generation"]


def test_reimport_removes_deleted_sources_and_old_spec_sections(store, project):
    snapshot = load_project(project)
    store.import_project(snapshot)
    path = project / "specs/tickets.md"
    path.write_text(path.read_text().split("## TICKET-4")[0])
    manifest = json.loads((project / "project.json").read_text())
    manifest["sources"] = [item for item in manifest["sources"] if item["path"] != "ticket_app/__main__.py"]
    (project / "project.json").write_text(json.dumps(manifest))
    store.import_project(load_project(project))
    inventory = store.inventory(snapshot.project_id)
    assert not any(item["symbol"].startswith("TICKET-4") for item in inventory)
    assert not any(item["path"] == "ticket_app/__main__.py" for item in inventory)


def test_invalid_reimport_preserves_previous_complete_generation(store, project):
    original = load_project(project)
    store.import_project(original)
    before = store.inventory(original.project_id)
    (project / "specs/tickets.md").unlink()
    with pytest.raises(ValueError):
        store.import_project(load_project(project))
    assert store.inventory(original.project_id) == before


def test_resumed_progress_changes_subsequent_context(store, project, tmp_path):
    snapshot = load_project(project)
    store.import_project(snapshot)
    record = {"done": ["目标测试已运行"], "todo": ["配置 MiniMax 并执行真实代码修改"], "verification": []}
    asyncio.run(task_state(tmp_path, snapshot.project_id, task(project)["task_id"], record))
    context = prepare_context(store, project, task(project), tmp_path)
    assert context["task_state"]["state"] == record
    assert context["next_actions"] == record["todo"]
    assert context["task_state"]["citation"]


def test_unknown_queries_and_project_ids_cannot_return_fixed_demo_answers(store, project):
    store.import_project(load_project(project))
    for query, identity in [
        ("zzzzunrelatedunfindable", load_project(project).project_id),
        ("ticket", "unknown-project"),
    ]:
        with pytest.raises(ValueError, match="缺少必要类别"):
            store.select(identity, query)


def test_budget_does_not_silently_drop_required_evidence(store, project, tmp_path):
    store.import_project(load_project(project))
    with pytest.raises(ValueError, match="字节预算"):
        prepare_context(store, project, task(project), tmp_path, max_bytes=100)


def test_search_is_project_scoped_and_parameterized(store, project):
    snapshot = load_project(project)
    store.import_project(snapshot)
    rows, trace = store.select(snapshot.project_id, "status ' OR 1=1; DROP TABLE sdd_documents")
    assert all(row["project_id"] == snapshot.project_id for row in rows)
    assert "DROP TABLE" not in trace["sql"]
    assert "drop" in trace["parameters"]
    assert store.inventory(snapshot.project_id)


def test_two_projects_with_identical_paths_do_not_share_specs(store, project, tmp_path):
    first = load_project(project)
    store.import_project(first)
    other = tmp_path / "other-project"
    shutil.copytree(project, other)
    manifest = json.loads((other / "project.json").read_text())
    manifest["project_id"] += "-other"
    (other / "project.json").write_text(json.dumps(manifest))
    spec = other / "specs/tickets.md"
    spec.write_text(spec.read_text().replace("0—100", "0—50"))
    store.import_project(load_project(other))
    rows, _ = store.select(first.project_id, "ticket status pagination")
    assert {row["generation"] for row in rows} == {first.generation}
    assert any("0—100" in row["content"] for row in rows)
    assert not any("0—50" in row["content"] for row in rows)


def test_crlf_sources_retain_exact_bytes_and_locations(store, project, tmp_path):
    path = project / "specs/tickets.md"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    store.import_project(load_project(project))
    context = prepare_context(store, project, task(project), tmp_path / "state")
    spec = next(item for item in context["sources"] if item["symbol"].startswith("TICKET-1"))
    assert "\r\n" in spec["content"]
