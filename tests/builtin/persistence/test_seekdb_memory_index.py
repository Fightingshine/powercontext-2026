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

"""Opt-in native seekdb regression: filtering must precede channel budgets."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import Engine, event

from powercontext.builtin.artifacts.memory import EmbeddingProfile, MemoryEntryInput, MemorySearchRequest, MemoryService
from powercontext.builtin.inference import EmbeddingResult
from powercontext.builtin.persistence.memory import RelationalMemoryBackend
from powercontext.builtin.persistence.seekdb import SeekDBConfig
from powercontext.builtin.persistence.seekdb.memory_index import SeekDBMemoryIndex
from powercontext.builtin.runtime import BuiltinConfig, open_builtin_contexts
from powercontext.builtin.tags import MemoryEntryTagTarget, TagFilter

pytestmark = pytest.mark.skipif(
    os.environ.get("POWERCONTEXT_TEST_NATIVE_SEEKDB") != "1", reason="requires native embedded seekdb"
)


class _Embedding:
    profile = EmbeddingProfile(profile_id="native-hybrid-filter", model="deterministic", dimension=3)

    async def embed(self, texts: tuple[str, ...], /) -> EmbeddingResult:
        return EmbeddingResult(
            vectors=tuple((0.8, 0.6, 0.0) if "selected" in value else (1.0, 0.0, 0.0) for value in texts)
        )


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_native_hybrid_filters_before_channel_limits(tmp_path) -> None:
    statements: list[tuple[str, tuple[object, ...] | dict[str, object] | None]] = []

    def record(_connection, _cursor, statement, parameters, _context, _executemany) -> None:
        if "UNION ALL" in statement and "pc_memory_vector_entries" in statement:
            statements.append((statement, parameters))

    async with open_builtin_contexts(
        BuiltinConfig(database=SeekDBConfig(path=tmp_path / "db")), embedding_model=_Embedding()
    ) as contexts:
        memory = (await contexts.get("scope-a")).artifacts.memory
        decoys = tuple(MemoryEntryInput(kind="fact", text=f"Alpha decoy number {index}.") for index in range(40))
        head = await memory.remember(
            memory=None,
            entries=(*decoys, MemoryEntryInput(kind="fact", text="Alpha selected target.")),
            mode="append",
        )
        index = SeekDBMemoryIndex(_Embedding.profile)
        secondary = MemoryService(
            backend=RelationalMemoryBackend(
                database=contexts.database, scope_id="scope-a", artifacts=contexts.repositories.artifacts, index=index
            ),
            embedding_model=_Embedding(),
        )
        excluded = await secondary.remember(memory=None, entries=decoys, mode="append")
        other = (await contexts.get("scope-b")).artifacts.memory
        other_head = await other.remember(memory=None, entries=decoys, mode="append")
        assert head is not None and excluded is not None and other_head is not None
        selected = next(entry for entry in await memory.entries(head) if "selected" in entry.text)
        target = MemoryEntryTagTarget(artifact_id=head.artifact_id, entry_id=selected.entry_id)
        empty = await contexts.records.get_tags("scope-a", target)
        await contexts.records.replace_tags("scope-a", target, ("Chosen", "rare"), expected_etag=empty.etag)
        request = MemorySearchRequest(
            query="alpha",
            analyzed_query="alpha",
            memories=(head.as_ref(),),
            candidate_limit=1,
            mode="hybrid",
            query_vector=(1.0, 0.0, 0.0),
            embedding_profile=_Embedding.profile,
        )
        event.listen(Engine, "before_cursor_execute", record)
        try:
            async with contexts.database.transaction() as connection:
                for tag_filter, expected in (
                    (TagFilter(tags=("chosen", "rare"), match="all"), True),
                    (TagFilter(tags=("chosen", "absent"), match="any"), True),
                    (TagFilter(tags=("chosen", "absent"), match="all"), False),
                ):
                    before = len(statements)
                    channels = await index.search(
                        connection, "scope-a", request.model_copy(update={"tag_filter": tag_filter})
                    )
                    assert len(statements) == before + 1
                    for hits in (channels.fts, channels.vector):
                        assert len(hits) == int(expected)
                        if expected:
                            assert hits[0].entry_id == selected.entry_id
                            assert hits[0].memory_ref == head.as_ref()
                    statement, parameters = statements[-1]
                    plan = "\n".join(
                        str(row[0]) for row in (await connection.exec_driver_sql(f"EXPLAIN {statement}", parameters))
                    )
                    assert "TEXT RETRIEVAL SCAN" in plan
                    assert "VECTOR INDEX" in plan
                channels = await index.search(connection, "scope-a", request)
                for hits in (channels.fts, channels.vector):
                    assert len(hits) == 1
                    assert hits[0].memory_ref == head.as_ref()
                both = await index.search(
                    connection, "scope-a", request.model_copy(update={"memories": (head.as_ref(), excluded.as_ref())})
                )
                for hits in (both.fts, both.vector):
                    assert len(hits) == 1
                    assert hits[0].memory_ref in (head.as_ref(), excluded.as_ref())
            public = await memory.search(
                "alpha", memories=(head,), mode="hybrid", limit=1, tag_filter=TagFilter(tags=("chosen", "rare"))
            )
            assert len(public.hits) == 1
            assert public.hits[0].entry_id == selected.entry_id
            assert public.hits[0].text == selected.text
            assert public.hits[0].matched_by == ("fts", "vector")
        finally:
            event.remove(Engine, "before_cursor_execute", record)
