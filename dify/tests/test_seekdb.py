"""Run only with ECHO_TEST_DB=1 against a dedicated, real seekdb database."""
import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from backend.store import RequestConflict, Store

pytestmark = pytest.mark.skipif(os.getenv("ECHO_TEST_DB") != "1", reason="requires real seekdb")
CASE = json.loads((Path(__file__).parents[1] / "backend" / "case.json").read_text())


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setenv("SEEKDB_DATABASE", "echo_archive_test" + uuid.uuid4().hex[:10])
    instance = Store(CASE)
    instance.initialize()
    yield instance
    # The database is generated above for this test and contains no user progress.
    with instance.connection(database=False) as conn, conn.cursor() as cursor:
        cursor.execute(f"DROP DATABASE `{instance.database}`")


def payload(action="look", target="", request_id=None, user="alice"):
    return {"user_id": user, "slot": "test", "request_id": request_id or str(uuid.uuid4()), "action": action, "target": target}


def test_real_seekdb_persistence_and_player_isolation(store):
    first = store.turn(payload("talk", "lin"))
    # A new Store has no process-local cache; progress must come from seekdb.
    second = Store(CASE).turn(payload())
    assert first["state"] == second["state"]
    assert second["notes"][0]["id"] == "access_code"
    assert store.turn(payload(user="bob"))["notes"] == []
    assert "OceanBase" in store.health()["server_version"]
    assert store.health()["seeded_records"] == 8


def test_atomic_retry_and_conflicting_request_id(store):
    request = payload("talk", "lin", "same-request")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: store.turn(request), range(4)))
    assert all(r == results[0] for r in results)
    assert results[0]["state"]["remaining"] == 8
    with pytest.raises(RequestConflict):
        store.turn({**request, "action": "rewind"})
    assert store.turn(payload())["state"]["remaining"] == 8


def test_complete_solution_reads_actual_database_facts(store):
    route = [("talk", "lin"), ("move", "gallery"), ("inspect", "cabinet"), ("move", "archive"),
             ("inspect", "transfer"), ("rewind", ""), ("move", "workshop"), ("inspect", "power_log"), ("accuse", "su")]
    for action, target in route:
        result = store.turn(payload(action, target))
    assert result["state"]["status"] == "won"
    assert {n["id"] for n in result["notes"]} == {"access_code", "cabinet", "transfer", "power_log"}
    with store.connection() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT COUNT(*) AS total FROM echo_turns")
        assert cursor.fetchone()["total"] == len(route)
