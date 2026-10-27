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

"""Native persistence, failure recovery and strict lifecycle input boundaries."""

from __future__ import annotations

import sqlite3
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from powercontext.artifacts import ArtifactRef, MemoryCitation
from powercontext.builtin.artifacts.memory import EmbeddingProfile, MemoryEntryInput
from powercontext.builtin.inference import EmbeddingResult
from powercontext.builtin.persistence.sqlite import SQLiteConfig
from powercontext.builtin.records import ArtifactWrite
from powercontext.builtin.runtime import (
    BuiltinConfig,
    CaptureSource,
    GetMemoryEntryRequest,
    RememberMemoryRequest,
    SearchMemoryRequest,
    SearchTopicMemoryRequest,
    open_builtin_runtime,
)
from powercontext.builtin.runtime.source_lifecycle import SourceLifecycleError, SourceLifecycleEvent
from powercontext.builtin.scope import ScopeDraft
from powercontext.sources import SourceRef


def event(node_id="left", *, sequence=1, available=False, **changes):
    values: dict[str, Any] = {
        "node_id": node_id,
        "revision": 3,
        "sequence": sequence,
        "available": available,
        "reason": "controlled",
    }
    return SourceLifecycleEvent(**(values | changes))


async def seed(runtime, name="graph"):
    assert runtime.scopes is not None
    assert runtime.lifecycle is not None
    sid = (await runtime.scopes.create(ScopeDraft(title=name, summary=name, idempotency_key=name))).scope_id
    service = runtime.lifecycle.for_scope(sid)
    refs = {}
    for node in ("left", "right"):
        receipt = await runtime.sources.for_scope(sid).capture(CaptureSource(source_id=node, content=node, metadata={}))
        refs[node] = receipt.source_ref
        await service.register_source(node, refs[node], revision=3)
    for node, parents, policy in (
        ("both", ("left", "right"), "all"),
        ("either", ("left", "right"), "any"),
        ("descendant", ("both",), "all"),
    ):
        result = await runtime.memory.for_scope(sid).remember(
            RememberMemoryRequest(entries=(MemoryEntryInput(kind="fact", text=f"{node} precise evidence"),))
        )
        assert result.entry is not None
        refs[node] = result.entry.citation
        await service.register_memory(node, refs[node], parents=parents, policy=policy)
    for node, parent in (("topicboth", "both"), ("topiceither", "either")):
        created = await runtime.records.for_scope(sid).create_artifact(
            "topic-memory", ArtifactWrite(content={"title": node, "summary": node, "detail": node})
        )
        refs[node] = ArtifactRef(family="topic-memory", artifact_id=created.artifact_id, revision=created.revision)
        await service.register_topic(node, refs[node], parents=(parent,), policy="all")
    return sid, service, refs


async def test_native_write_failure_rolls_back_and_same_event_recovers_after_restart(tmp_path):
    database = tmp_path / "retry.db"
    config = BuiltinConfig(database=SQLiteConfig(url=f"sqlite+aiosqlite:///{database}"))
    async with open_builtin_runtime(config) as runtime:
        sid, service, refs = await seed(runtime)
        before = (await runtime.memory.for_scope(sid).list()).memory_ref
        assert before is not None
        # This fires after the native Memory commit starts replacing projections.
        with sqlite3.connect(database) as connection:
            connection.execute(
                "CREATE TRIGGER interrupt_lifecycle BEFORE DELETE ON pc_memory_entry_heads "
                "BEGIN SELECT RAISE(ABORT, 'controlled lifecycle failure'); END"
            )
        with pytest.raises(IntegrityError, match="controlled lifecycle failure"):
            await service.apply(event())
        assert (await runtime.memory.for_scope(sid).list()).memory_ref == before
        assert await service.resolve("left", purpose="generation") == refs["left"]
        assert len((await runtime.memory.for_scope(sid).list()).entries) == 3
        assert (await runtime.topic_memory.for_scope(sid).search(SearchTopicMemoryRequest(query="topicboth"))).hits
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER interrupt_lifecycle")
    async with open_builtin_runtime(config) as runtime:
        assert runtime.lifecycle is not None
        service = runtime.lifecycle.for_scope(sid)
        assert await service.apply(event()) == ["either", "right", "topiceither"]
        current = (await runtime.memory.for_scope(sid).list()).memory_ref
        assert current is not None
        assert current.revision == before.revision + 1
        assert await service.apply(event()) == ["either", "right", "topiceither"]
        assert (await runtime.memory.for_scope(sid).list()).memory_ref == current
        rejected = await runtime.topic_memory.for_scope(sid).search(SearchTopicMemoryRequest(query="topicboth"))
        assert not rejected.hits
        assert rejected.admission is not None
        assert rejected.admission.rejected is not None
        assert rejected.admission.rejected >= 1
        with pytest.raises(SourceLifecycleError):
            await service.apply(event(reason="conflicting reason"))
        for node in ("both", "descendant"):
            with pytest.raises(SourceLifecycleError):
                await service.resolve(node, purpose="generation")
            assert await service.resolve(node, purpose="audit") == refs[node]
            original = await runtime.memory.for_scope(sid).get(GetMemoryEntryRequest(citation=refs[node]))
            assert original.entry.text == f"{node} precise evidence"
        await service.apply(event(sequence=2, available=True))
        restored = await runtime.memory.for_scope(sid).list()
        versions = {item.entry.entry_id: item.entry.entry_version_id for item in restored.entries}
        assert all(
            versions[refs[node].entry_id] == refs[node].entry_version_id for node in ("both", "either", "descendant")
        )
        await service.apply(event(sequence=3, available=True))
        assert (await runtime.memory.for_scope(sid).list()).memory_ref == restored.memory_ref


async def test_same_node_names_are_isolated_and_registration_replay_preserves_withdrawal(tmp_path):
    database = tmp_path / "scopes.db"
    config = BuiltinConfig(database=SQLiteConfig(url=f"sqlite+aiosqlite:///{database}"))
    async with open_builtin_runtime(config) as runtime:
        left, service, refs = await seed(runtime, "left-scope")
        right, untouched, right_refs = await seed(runtime, "right-scope")
        await service.apply(event())
        before = (await runtime.memory.for_scope(left).list()).memory_ref
        await service.register_source("left", refs["left"], revision=3)
        await service.register_memory("both", refs["both"], parents=("right", "left"), policy="all")
        assert (await runtime.memory.for_scope(left).list()).memory_ref == before
        with pytest.raises(SourceLifecycleError):
            await service.resolve("both", purpose="generation")
        assert await untouched.resolve("both", purpose="generation") == right_refs["both"]
    async with open_builtin_runtime(config) as runtime:
        assert runtime.lifecycle is not None
        assert len((await runtime.memory.for_scope(left).list()).entries) == 1
        assert len((await runtime.memory.for_scope(right).list()).entries) == 3
        assert await runtime.lifecycle.for_scope(right).resolve("left", purpose="generation") == right_refs["left"]


async def test_registration_requires_readable_references_and_valid_immutable_dependencies():
    async with open_builtin_runtime(BuiltinConfig(database=SQLiteConfig())) as runtime:
        sid, service, refs = await seed(runtime)
        missing = SourceRef(source_type="content", source_id="missing")
        with pytest.raises(SourceLifecycleError):
            await service.register_source("missing", missing, revision=3)
        invalid = MemoryCitation(
            memory_ref=ArtifactRef(family="memory", artifact_id="missing", revision=1),
            entry_id="missing",
            entry_version_id="missing",
        )
        with pytest.raises(SourceLifecycleError):
            await service.register_memory("missing-memory", invalid, parents=("left",), policy="all")
        with pytest.raises(SourceLifecycleError):
            await service.register_topic(
                "missing-topic",
                ArtifactRef(family="topic-memory", artifact_id="missing", revision=1),
                parents=("left",),
                policy="all",
            )
        for parents, policy in (
            (("missing",), "all"),
            (("left", "left"), "any"),
            (("cycle",), "all"),
            (("left",), "invalid"),
        ):
            with pytest.raises(SourceLifecycleError):
                await service.register_memory("cycle", refs["both"], parents=parents, policy=policy)
        with pytest.raises(SourceLifecycleError):
            await service.register_source("left", refs["right"], revision=3)
        with pytest.raises(SourceLifecycleError):
            await service.register_source("invalid", refs["left"], revision=True)
        with pytest.raises(SourceLifecycleError):
            await service.apply(event("both"))
        with pytest.raises(SourceLifecycleError):
            await service.resolve("left", purpose="invalid")
        with pytest.raises(SourceLifecycleError):
            await service.resolve("unknown", purpose="audit")
        assert len((await runtime.memory.for_scope(sid).list()).entries) == 3


async def test_long_unicode_id_reason_and_large_sequence_are_preserved(tmp_path):
    database = tmp_path / "unicode.db"
    config = BuiltinConfig(database=SQLiteConfig(url=f"sqlite+aiosqlite:///{database}"))
    node_id = "来源🌊" * 300
    sequence = 10**40
    change = event(node_id, sequence=sequence, reason="撤回原因" * 1000)
    async with open_builtin_runtime(config) as runtime:
        sid, service, _refs = await seed(runtime)
        # A separate captured Source avoids a conflicting physical binding.
        receipt = await runtime.sources.for_scope(sid).capture(
            CaptureSource(source_id="unicode", content="evidence", metadata={})
        )
        await service.register_source(node_id, receipt.source_ref, revision=3)
        created = await runtime.memory.for_scope(sid).remember(
            RememberMemoryRequest(entries=(MemoryEntryInput(kind="fact", text="Unicode supported evidence"),))
        )
        assert created.entry is not None
        await service.register_memory("unicode-child", created.entry.citation, parents=(node_id,), policy="all")
        await service.apply(change)
        with pytest.raises(SourceLifecycleError):
            await service.resolve("unicode-child", purpose="generation")
    async with open_builtin_runtime(config) as runtime:
        assert runtime.lifecycle is not None
        service = runtime.lifecycle.for_scope(sid)
        before = (await runtime.memory.for_scope(sid).list()).memory_ref
        await service.apply(change)
        assert (await runtime.memory.for_scope(sid).list()).memory_ref == before
        await service.apply(event(node_id, sequence=sequence + 1, available=True))
        assert await service.resolve("unicode-child", purpose="generation") == created.entry.citation


async def test_native_vector_and_hybrid_recall_exclude_withdrawn_content_and_restore():
    class Embedding:
        profile = EmbeddingProfile(profile_id="lifecycle-vector", model="offline", dimension=2)

        async def embed(self, texts):
            return EmbeddingResult(vectors=tuple((1.0, 0.0) for _ in texts))

    async with open_builtin_runtime(BuiltinConfig(database=SQLiteConfig()), embedding_model=Embedding()) as runtime:
        sid, service, refs = await seed(runtime)
        await service.apply(event())
        for mode in ("vector", "hybrid"):
            result = await runtime.memory.for_scope(sid).search(
                SearchMemoryRequest(query="precise evidence", mode=mode)
            )
            assert {hit.entry_id for hit in result.hits} == {refs["either"].entry_id}
        result = await runtime.topic_memory.for_scope(sid).search(SearchTopicMemoryRequest(query="topicboth", limit=20))
        assert all(hit.artifact_ref != refs["topicboth"] for hit in result.hits)
        browsed = await runtime.topic_memory.for_scope(sid).browse(limit=20)
        assert [item.artifact_ref for item in browsed] == [refs["topiceither"]]
        await service.apply(event(sequence=2, available=True))
        restored = await runtime.memory.for_scope(sid).search(
            SearchMemoryRequest(query="precise evidence", mode="vector")
        )
        assert len(restored.hits) == 3
        result = await runtime.topic_memory.for_scope(sid).search(SearchTopicMemoryRequest(query="topicboth", limit=20))
        assert any(hit.artifact_ref == refs["topicboth"] for hit in result.hits)


@pytest.mark.parametrize(
    "changes",
    [
        {"node_id": "  "},
        {"node_id": 4},
        {"reason": "\t"},
        {"reason": 7},
        {"revision": True},
        {"revision": 1.0},
        {"revision": "3"},
        {"sequence": False},
        {"sequence": 1.0},
        {"sequence": "1"},
        {"available": 0},
        {"available": "false"},
        {"extra": "unexpected"},
    ],
)
def test_event_rejects_coercion_blank_strings_and_unknown_fields(changes):
    values = {"node_id": "left", "revision": 3, "sequence": 1, "available": False, "reason": "controlled"}
    with pytest.raises(ValidationError):
        SourceLifecycleEvent(**(values | changes))
