# Copyright (c) 2026 OceanBase.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Paired same-database public-sample observations; not the private quality gate."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from time import perf_counter
from typing import Any
from unittest.mock import patch

from sqlalchemy import Engine, event

from powercontext.builtin.artifacts.memory import EmbeddingProfile, MemoryEntryInput
from powercontext.builtin.inference import EmbeddingResult
from powercontext.builtin.persistence.memory_index import CompositeMemoryIndex
from powercontext.builtin.persistence.seekdb import SeekDBConfig
from powercontext.builtin.persistence.seekdb.memory_index import SeekDBMemoryIndex
from powercontext.builtin.runtime import BuiltinConfig, open_builtin_contexts
from powercontext.builtin.tags import MemoryEntryTagTarget, TagFilter


class _OfflineEmbedding:
    profile = EmbeddingProfile(profile_id="public-sample-hash-384-v1", model="offline-hash", dimension=384)

    async def embed(self, texts: tuple[str, ...], /) -> EmbeddingResult:
        return EmbeddingResult(vectors=tuple(self._vector(text) for text in texts))

    @staticmethod
    def _vector(text: str) -> tuple[float, ...]:
        values = [0.1] * 384
        for token in re.findall(r"\w+", text.casefold()):
            bucket = int.from_bytes(hashlib.sha256(token.encode()).digest()[:4], "big") % 384
            values[bucket] += 1.0
        norm = math.sqrt(sum(value * value for value in values))
        return tuple(value / norm for value in values)


@contextmanager
def _capture() -> Iterator[list[tuple[str, object]]]:
    rows: list[tuple[str, object]] = []

    def record(_connection, _cursor, statement, parameters, _context, _executemany) -> None:
        if not statement.lstrip().upper().startswith("EXPLAIN") and (
            "AGAINST" in statement or "l2_distance" in statement
        ):
            rows.append((statement, parameters))

    event.listen(Engine, "before_cursor_execute", record)
    try:
        yield rows
    finally:
        event.remove(Engine, "before_cursor_execute", record)


class _ObservationError(AssertionError):
    pass


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise _ObservationError(reason)


async def _search(memory, head, query, tagged, native):
    # Both paths share exactly the imported identities, DB, head and vectors.
    implementation = SeekDBMemoryIndex.search if native else CompositeMemoryIndex.search
    with patch.object(SeekDBMemoryIndex, "search", implementation), _capture() as sql:
        start = perf_counter()
        result = await memory.search(
            query,
            memories=(head,),
            mode="hybrid",
            limit=10,
            tag_filter=TagFilter(tags=("sample",)) if tagged else None,
        )
        elapsed_ms = (perf_counter() - start) * 1000
    return result, sql, elapsed_ms


def _validate(result, head, exact):
    identities = []
    for hit in result.hits:
        entry = exact[hit.entry_id]
        _require(
            hit.memory_ref == head.as_ref()
            and hit.entry_version_id == entry.entry_version_id
            and hit.text == entry.text
            and bool(hit.matched_by)
            and set(hit.matched_by) <= {"fts", "vector"},
            "invalid exact hit",
        )
        identities.append((hit.entry_id, hit.entry_version_id))
    _require(len(identities) == len(set(identities)), "duplicate identity")


async def _pair(contexts, memory, head, query, exact, tagged, order, plans):
    await _search(memory, head, query, tagged, True)
    await _search(memory, head, query, tagged, False)
    runs = {}
    for native in order:
        result, sql, elapsed = await _search(memory, head, query, tagged, native)
        _require(len(sql) == (1 if native else 2), "unexpected candidate statement count")
        _validate(result, head, exact)
        repeated, _, _ = await _search(memory, head, query, tagged, native)
        _require(result.hits == repeated.hits, "unstable repeated ranking")
        runs["native" if native else "frozen"] = {
            "latency_ms": elapsed,
            "candidate_statements": len(sql),
            "hits": [hit.model_dump(mode="json") for hit in result.hits],
        }
        key = "tagged" if tagged else "untagged"
        if native and key not in plans:
            statement, parameters = sql[0]
            async with contexts.database.transaction() as connection:
                plan = "\n".join(
                    str(row[0]) for row in (await connection.exec_driver_sql(f"EXPLAIN {statement}", parameters)).all()
                )
            _require("TEXT RETRIEVAL SCAN" in plan and "VECTOR INDEX" in plan, plan)
            plans[key] = plan
    return runs


async def main(sample: dict[str, Any], digest: str) -> None:
    observations: list[dict[str, object]] = []
    plans: dict[str, str] = {}
    embedding = _OfflineEmbedding()
    with tempfile.TemporaryDirectory(prefix="pc-hybrid-observe-") as directory:
        async with open_builtin_contexts(
            BuiltinConfig(database=SeekDBConfig(path=Path(directory) / "db")), embedding_model=embedding
        ) as contexts:
            for scope_number in range(3):
                scope = f"public-{scope_number}"
                memory = (await contexts.get(scope)).artifacts.memory
                head = await memory.remember(
                    memory=None,
                    entries=tuple(
                        MemoryEntryInput(kind="fact", text=f"{document['title']}\n{document['text']}")
                        for document in sample["documents"]
                    ),
                    mode="append",
                )
                if head is None:
                    raise _ObservationError
                versions = await memory.entries(head)
                exact = {entry.entry_id: entry for entry in versions}
                for entry in versions:
                    target = MemoryEntryTagTarget(artifact_id=head.artifact_id, entry_id=entry.entry_id)
                    empty = await contexts.records.get_tags(scope, target)
                    await contexts.records.replace_tags(scope, target, ("sample",), expected_etag=empty.etag)
                for query_number, query in enumerate(sample["queries"]):
                    order = (True, False) if (scope_number + query_number) % 2 == 0 else (False, True)
                    for tagged in (False, True):
                        runs = await _pair(contexts, memory, head, query["text"], exact, tagged, order, plans)
                        observations.append({
                            "scope": scope,
                            "query_id": query["id"],
                            "tagged": tagged,
                            "order": ["native" if native else "frozen" for native in order],
                            "runs": runs,
                            "same_ranked_tuple": runs["native"]["hits"] == runs["frozen"]["hits"],
                        })
    print(
        json.dumps(
            {
                "scope": "public smoke observations only; not official quality or latency acceptance",
                "sample_sha256": digest,
                "document_count_per_scope": len(sample["documents"]),
                "original_query_count": len(sample["queries"]),
                "embedding": embedding.profile.model_dump(),
                "embedding_origin": "local deterministic token hash, NOT official fixed vectors",
                "quality_metrics": None,
                "plans": plans,
                "observations": observations,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    payload = Path(sys.argv[1]).read_bytes()
    asyncio.run(main(json.loads(payload), hashlib.sha256(payload).hexdigest()))
