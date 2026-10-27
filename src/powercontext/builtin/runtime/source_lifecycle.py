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

"""Persistent evidence dependencies and atomic native Memory eligibility changes."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Callable
from graphlib import TopologicalSorter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from powercontext.artifacts import ArtifactRef, MemoryCitation
from powercontext.builtin.artifacts.memory import MemoryService
from powercontext.builtin.persistence.artifacts import ArtifactRepository
from powercontext.builtin.persistence.database import AsyncDatabase
from powercontext.builtin.persistence.errors import RepositoryNotFoundError
from powercontext.builtin.persistence.sources import SourceRepository
from powercontext.builtin.persistence.tables import SOURCE_LIFECYCLE_EVENTS_TABLE, SOURCE_LIFECYCLE_NODES_TABLE
from powercontext.builtin.sources import validate_scope_id
from powercontext.errors import ArtifactNotFoundError
from powercontext.sources import SourceRef

_Reference = SourceRef | MemoryCitation | ArtifactRef
_Kind = Literal["source", "memory", "topic-memory"]
_Policy = Literal["all", "any"]
MemoryFactory = Callable[[str, AsyncConnection], MemoryService]


class SourceLifecycleError(ValueError):
    """A lifecycle binding, dependency, event or resolution is invalid."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class SourceLifecycleEvent(BaseModel):
    """A strictly typed, monotonically sequenced Source state declaration."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    node_id: str
    revision: int = Field(gt=0)
    sequence: int = Field(gt=0)
    available: bool
    reason: str

    @field_validator("node_id", "reason")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("blank")
        return value


class _Node(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    node_id: str
    kind: _Kind
    reference: _Reference
    parents: tuple[str, ...] = ()
    policy: _Policy = "all"
    revision: int = 1
    available: bool = True
    last_event: SourceLifecycleEvent | None = None


def _node_id(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SourceLifecycleError("node-id")
    return value


def _key(value: str) -> str:
    """Bound SQL identities without restricting public node IDs or integers."""

    return hashlib.sha256(value.encode()).hexdigest()


def _identity(node: _Node) -> tuple[object, ...]:
    ref = node.reference
    if isinstance(ref, MemoryCitation):
        return node.kind, ref.memory_ref.artifact_id, ref.entry_id
    if isinstance(ref, ArtifactRef):
        return node.kind, ref.artifact_id, ref.revision
    return node.kind, ref.source_type, ref.source_id


class ScopedSourceLifecycle:
    """Own one immutable DAG; all writes join one database transaction.

    A single writer registers parents before children. References identify
    exact historical content; only usage eligibility changes on propagation.
    """

    def __init__(self, application: SourceLifecycleApplication, scope_id: str) -> None:
        self._app = application
        self.scope_id = validate_scope_id(scope_id)

    async def register_source(self, node_id: str, source_ref: SourceRef, *, revision: int) -> None:
        if not isinstance(source_ref, SourceRef) or type(revision) is not int or revision < 1:
            raise SourceLifecycleError("source-binding")
        await self._register(_Node(node_id=_node_id(node_id), kind="source", reference=source_ref, revision=revision))

    async def register_memory(
        self, node_id: str, citation: MemoryCitation, *, parents: tuple[str, ...], policy: _Policy
    ) -> None:
        if not isinstance(citation, MemoryCitation) or citation.memory_ref.family != "memory":
            raise SourceLifecycleError("memory-binding")
        await self._register(self._derived(node_id, "memory", citation, parents, policy))

    async def register_topic(
        self, node_id: str, artifact_ref: ArtifactRef, *, parents: tuple[str, ...], policy: _Policy
    ) -> None:
        if not isinstance(artifact_ref, ArtifactRef) or artifact_ref.family != "topic-memory":
            raise SourceLifecycleError("topic-binding")
        await self._register(self._derived(node_id, "topic-memory", artifact_ref, parents, policy))

    @staticmethod
    def _derived(node_id: str, kind: _Kind, reference: _Reference, parents: tuple[str, ...], policy: _Policy) -> _Node:
        node_id = _node_id(node_id)
        if isinstance(parents, str) or not parents or policy not in ("all", "any"):
            raise SourceLifecycleError("dependencies")
        parents = tuple(_node_id(parent) for parent in parents)
        if node_id in parents or len(set(parents)) != len(parents):
            raise SourceLifecycleError("dependencies")
        return _Node(node_id=node_id, kind=kind, reference=reference, parents=tuple(sorted(parents)), policy=policy)

    async def _load(self, connection: AsyncConnection) -> dict[str, _Node]:
        table = SOURCE_LIFECYCLE_NODES_TABLE
        payloads = await connection.scalars(select(table.c.payload).where(table.c.scope_id == self.scope_id))
        nodes = (_Node.model_validate_json(payload) for payload in payloads)
        return {node.node_id: node for node in nodes}

    async def _save(self, connection: AsyncConnection, node: _Node, *, new: bool = False) -> None:
        table = SOURCE_LIFECYCLE_NODES_TABLE
        ref = node.reference
        values = {
            "kind": node.kind,
            "artifact_id": ref.artifact_id if isinstance(ref, ArtifactRef) else None,
            "artifact_revision": ref.revision if isinstance(ref, ArtifactRef) else None,
            "available": node.available,
            "payload": node.model_dump_json().encode(),
        }
        statement = (
            insert(table).values(scope_id=self.scope_id, node_id=_key(node.node_id), **values)
            if new
            else update(table)
            .where(table.c.scope_id == self.scope_id, table.c.node_id == _key(node.node_id))
            .values(**values)
        )
        await connection.execute(statement)

    async def _read_reference(self, connection: AsyncConnection, node: _Node) -> None:
        ref = node.reference
        try:
            if isinstance(ref, SourceRef):
                await self._app._sources.get(connection, self.scope_id, ref)
            elif isinstance(ref, MemoryCitation):
                await self._app._memory(self.scope_id, connection).validate_citation(ref)
            else:
                await self._app._artifacts.get(connection, self.scope_id, ref)
        except (RepositoryNotFoundError, ArtifactNotFoundError, ValueError) as error:
            raise SourceLifecycleError("unreadable-reference") from error

    async def _register(self, node: _Node) -> None:
        async with self._app._database.transaction() as connection:
            nodes = await self._load(connection)
            existing = nodes.get(node.node_id)
            if existing is not None:
                binding = ("kind", "reference", "parents", "policy", "revision")
                if any(getattr(existing, field) != getattr(node, field) for field in binding):
                    raise SourceLifecycleError("binding-conflict")
                await self._read_reference(connection, existing)
                return
            if any(parent not in nodes for parent in node.parents):
                raise SourceLifecycleError("missing-parent")
            if any(_identity(other) == _identity(node) for other in nodes.values()):
                raise SourceLifecycleError("reference-already-bound")
            await self._read_reference(connection, node)
            if node.parents:
                support = [nodes[parent].available for parent in node.parents]
                node = node.model_copy(update={"available": all(support) if node.policy == "all" else any(support)})
            await self._sync_memory(connection, (node,), "source_lifecycle:register")
            await self._save(connection, node, new=True)

    async def _sync_memory(self, connection: AsyncConnection, nodes: tuple[_Node, ...], reason: str) -> None:
        grouped: dict[str, list[_Node]] = defaultdict(list)
        for node in nodes:
            if isinstance(node.reference, MemoryCitation):
                grouped[node.reference.memory_ref.artifact_id].append(node)
        service = self._app._memory(self.scope_id, connection)
        for artifact_id, bindings in grouped.items():
            current = await service.head(artifact_id)
            entries = {entry.entry_id: entry for entry in await service.entries(current)}
            states = {entry.entry_id: entry.state for entry in current.content.manifest.entries}
            for available in (False, True):
                changes = []
                for node in bindings:
                    ref = node.reference
                    if not isinstance(ref, MemoryCitation):
                        continue
                    entry = entries.get(ref.entry_id)
                    if entry is None or entry.entry_version_id != ref.entry_version_id:
                        raise SourceLifecycleError("bound-content-changed")
                    target = "active" if node.available else "inactive"
                    if node.available == available and states[ref.entry_id] != target:
                        changes.append(entry)
                if changes:
                    transition = service.reactivate if available else service.forget
                    current = await transition(current, entries=tuple(changes), reason=reason)

    async def apply(self, event: SourceLifecycleEvent) -> list[str]:
        if not isinstance(event, SourceLifecycleEvent):
            raise SourceLifecycleError("event")
        async with self._app._database.transaction() as connection:
            nodes = await self._load(connection)
            root = nodes.get(event.node_id)
            if root is None or root.kind != "source" or root.revision != event.revision:
                raise SourceLifecycleError("event-source-or-revision")
            previous = root.last_event
            if previous is not None and event.sequence <= previous.sequence:
                if event != previous:
                    raise SourceLifecycleError("event-sequence")
                return sorted(node_id for node_id, node in nodes.items() if node.available)
            original = dict(nodes)
            nodes[root.node_id] = root.model_copy(update={"available": event.available, "last_event": event})
            for node_id in TopologicalSorter({key: node.parents for key, node in nodes.items()}).static_order():
                node = nodes[node_id]
                if node.parents:
                    support = [nodes[parent].available for parent in node.parents]
                    nodes[node_id] = node.model_copy(
                        update={"available": all(support) if node.policy == "all" else any(support)}
                    )
            changed = tuple(node for node_id, node in nodes.items() if node != original[node_id])
            await self._sync_memory(
                connection, changed, f"source_lifecycle:{_key(event.node_id)}:{_key(str(event.sequence))}"
            )
            for node in changed:
                await self._save(connection, node)
            await connection.execute(
                insert(SOURCE_LIFECYCLE_EVENTS_TABLE).values(
                    scope_id=self.scope_id,
                    node_id=_key(event.node_id),
                    sequence_key=_key(str(event.sequence)),
                    payload=event.model_dump_json().encode(),
                )
            )
            return sorted(node_id for node_id, node in nodes.items() if node.available)

    async def resolve(self, node_id: str, *, purpose: Literal["generation", "audit"]) -> _Reference:
        node_id = _node_id(node_id)
        if purpose not in ("generation", "audit"):
            raise SourceLifecycleError("purpose")
        async with self._app._database.transaction() as connection:
            node = (await self._load(connection)).get(node_id)
            if node is None or (purpose == "generation" and not node.available):
                raise SourceLifecycleError("unavailable-or-unknown-node")
            await self._read_reference(connection, node)
            return node.reference


class SourceLifecycleApplication:
    """Select a persistent lifecycle service for one scope."""

    def __init__(
        self,
        database: AsyncDatabase,
        sources: SourceRepository,
        artifacts: ArtifactRepository,
        memory: MemoryFactory,
    ) -> None:
        self._database = database
        self._sources = sources
        self._artifacts = artifacts
        self._memory = memory

    def for_scope(self, scope_id: str, /) -> ScopedSourceLifecycle:
        return ScopedSourceLifecycle(self, scope_id)


__all__ = ["SourceLifecycleApplication", "SourceLifecycleError", "SourceLifecycleEvent"]
