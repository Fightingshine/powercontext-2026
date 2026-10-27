import json

import pytest

from sdd_context.project import digest, load_project, query_terms


def test_sources_have_resolvable_exact_locations(project):
    snapshot = load_project(project)
    assert {doc.kind for doc in snapshot.documents} == {"spec", "code", "test"}
    for doc in snapshot.documents:
        path = project / doc.path
        lines = path.read_text().splitlines(keepends=True)
        assert "".join(lines[doc.start_line - 1 : doc.end_line]) == doc.content
        assert digest(path.read_bytes()) == doc.source_sha256
    assert any(doc.symbol.startswith("TICKET-3") for doc in snapshot.documents)
    assert any(doc.symbol == "list_tickets" for doc in snapshot.documents)


def test_content_updates_change_generation_and_preserve_source_identity(project):
    before = load_project(project)
    path = project / "specs/tickets.md"
    path.write_text(path.read_text().replace("0—100", "0—50"))
    after = load_project(project)
    assert before.generation != after.generation
    assert [doc.document_id for doc in before.documents] == [doc.document_id for doc in after.documents]


@pytest.mark.parametrize("path", ["../outside.txt", "/tmp/outside.txt"])
def test_rejects_sources_outside_root(project, path):
    manifest = json.loads((project / "project.json").read_text())
    manifest["sources"][0]["path"] = path
    (project / "project.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="工程目录"):
        load_project(project)


def test_rejects_symlink_escape(project, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("## outside")
    (project / "specs/tickets.md").unlink()
    (project / "specs/tickets.md").symlink_to(outside)
    with pytest.raises(ValueError, match="工程目录"):
        load_project(project)


def test_missing_file_is_not_a_citation(project):
    (project / "ticket_app/service.py").unlink()
    with pytest.raises(ValueError, match="不存在"):
        load_project(project)


def test_requires_all_three_source_kinds(project):
    manifest = json.loads((project / "project.json").read_text())
    manifest["sources"] = [item for item in manifest["sources"] if item["kind"] != "test"]
    (project / "project.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="同时声明"):
        load_project(project)


def test_duplicate_spec_identity_rejected(project):
    path = project / "specs/tickets.md"
    path.write_text("## TICKET-1\nfirst\n## TICKET-1\nsecond\n")
    with pytest.raises(ValueError, match="重名"):
        load_project(project)


def test_query_terms_do_not_turn_text_into_sql():
    assert query_terms("status status pagination ' OR 1=1; DROP TABLE sdd_documents") == [
        "status",
        "pagination",
        "or",
        "drop",
        "table",
        "sdd_documents",
    ]
    with pytest.raises(ValueError):
        query_terms("?!")
