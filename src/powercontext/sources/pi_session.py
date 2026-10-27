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

"""Captured Pi v3 branch evidence and durable, immutable-history imports."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from powercontext.sources.connectors import (
    ConnectorRunCompletion,
    ConnectorRunSession,
    ConnectorRunStatus,
    ConnectorSubmissionStatus,
)
from powercontext.sources.definitions import SourceDefinition, SourceProjection
from powercontext.sources.models import Source, SourceMaterialization
from powercontext.sources.projections import TEXT_EVIDENCE_PROJECTION_KEY, TextEvidence


class PiSessionInput(BaseModel):
    """One complete UTF-8 JSONL archive and its optional selected leaf."""

    content: bytes
    leaf_id: str | None = None


class PiEventInput(BaseModel):
    """One visible event, including its complete original JSON record."""

    model_config = ConfigDict(frozen=True)

    session_id: str = Field(min_length=1)
    event_id: str = Field(min_length=1)
    parent_id: str | None
    event_type: str
    role: str
    content: str
    record: dict[str, JsonValue]


class PiEventSource(Source):
    """Self-contained captured evidence, independent of the original file."""

    source_id: str
    event: PiEventInput


@dataclass(frozen=True)
class _ParsedSession:
    session_id: str
    records: dict[str, dict[str, JsonValue]]
    events: tuple[PiEventInput, ...]


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _event_identity(session_id: str, event_id: str) -> str:
    # Hash an unambiguous pair so even long or delimiter-containing IDs stay bounded.
    digest = hashlib.sha256(_canonical_json([session_id, event_id]).encode("utf-8")).hexdigest()
    return f"pi:{digest}"


def _record_digest(record: dict[str, JsonValue]) -> str:
    return hashlib.sha256(_canonical_json(record).encode("utf-8")).hexdigest()


def _string(value: object, field: str, *, nonempty: bool = False) -> str:
    if not isinstance(value, str) or (nonempty and not value):
        raise ValueError(f"Pi {field} must be a string{' with non-empty content' if nonempty else ''}")  # noqa: TRY003
    return value


def _visible_content(value: object, *, tool_calls: bool = False) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if not isinstance(value, list):
        raise ValueError("Pi content must be a string or block array")  # noqa: TRY003, TRY004
    parts: list[str] = []
    for block in value:
        if not isinstance(block, dict):
            raise ValueError("Pi content blocks must be objects")  # noqa: TRY003, TRY004
        if block.get("type") == "text":
            parts.append(_string(block.get("text"), "text"))
        elif block.get("type") == "toolCall" and tool_calls:
            name = _string(block.get("name"), "tool name", nonempty=True)
            call_id = _string(block.get("id"), "tool call ID", nonempty=True)
            if "arguments" not in block:
                raise ValueError("Pi tool call is missing arguments")  # noqa: TRY003
            parts.append(f"[tool_call {name} {call_id}] {_canonical_json(block.get('arguments'))}")
    return "\n".join(parts)


def _visible_event(session_id: str, record: dict[str, JsonValue]) -> PiEventInput | None:
    event_type = _string(record.get("type"), "event type", nonempty=True)
    if event_type == "message":
        message = record.get("message")
        if not isinstance(message, dict):
            raise ValueError("Pi message must be an object")  # noqa: TRY003
        role = _string(message.get("role"), "message role", nonempty=True)
        if role == "bashExecution":
            command = _string(message.get("command"), "bash command")
            output = _string(message.get("output", ""), "bash output")
            body = f"$ {command}\n{output}"
        else:
            body = _visible_content(message.get("content"), tool_calls=True)
            if role == "toolResult":
                name = _string(message.get("toolName"), "tool result name", nonempty=True)
                call_id = _string(message.get("toolCallId"), "tool result call ID", nonempty=True)
                body = f"[tool_result {name} {call_id}] {body}"
    elif event_type in {"compaction", "branch_summary"}:
        role = event_type
        body = _string(record.get("summary"), "summary")
    elif event_type == "custom_message":
        role = "custom"
        body = _visible_content(record.get("content"))
    else:
        return None
    if not body:
        return None
    return PiEventInput(
        session_id=session_id,
        event_id=cast(str, record["id"]),
        parent_id=cast(str | None, record["parentId"]),
        event_type=event_type,
        role=role,
        content=f"{role}: {body}",
        record=record,
    )


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")  # noqa: TRY003


def _session_id(header: object) -> str:
    if (
        not isinstance(header, dict)
        or header.get("type") != "session"
        or type(header.get("version")) is not int
        or header.get("version") != 3
    ):
        raise ValueError("Pi archive must start with a version 3 session")  # noqa: TRY003
    return _string(header.get("id"), "session ID", nonempty=True)


def _read_records(content: bytes) -> tuple[str, dict[str, dict[str, JsonValue]]]:
    entries = (
        json.loads(line, parse_constant=_reject_json_constant)
        for line in content.decode("utf-8-sig").split("\n")
        if line.strip()
    )
    session_id = _session_id(next(entries, None))
    records: dict[str, dict[str, JsonValue]] = {}
    for record in entries:
        if not isinstance(record, dict):
            raise ValueError("Pi JSONL records must be objects")  # noqa: TRY003, TRY004
        event_id = _string(record.get("id"), "event ID", nonempty=True)
        if event_id in records:
            raise ValueError("Pi event IDs must be unique")  # noqa: TRY003
        if "parentId" not in record:
            raise ValueError("Pi event must declare parentId")  # noqa: TRY003
        parent = record["parentId"]
        if parent is not None and (not isinstance(parent, str) or parent not in records):
            raise ValueError("Pi parent must reference an earlier node")  # noqa: TRY003
        records[event_id] = record
    return session_id, records


def _parse_session(value: PiSessionInput) -> _ParsedSession:
    session_id, records = _read_records(value.content)
    visible = {event_id: _visible_event(session_id, record) for event_id, record in records.items()}
    leaf = value.leaf_id if value.leaf_id is not None else next(reversed(records), None)
    if leaf is not None and leaf not in records:
        raise ValueError("Pi selected leaf does not exist")  # noqa: TRY003
    events: list[PiEventInput] = []
    while leaf is not None:
        event = visible[leaf]
        if event is not None:
            events.append(event)
        leaf = cast(str | None, records[leaf]["parentId"])
    return _ParsedSession(session_id=session_id, records=records, events=tuple(reversed(events)))


def parse_pi_session(value: PiSessionInput) -> tuple[PiEventInput, ...]:
    """Validate the entire archive, then return the selected root-to-leaf evidence."""

    return _parse_session(value).events


class _PiEventProjection:
    name = TEXT_EVIDENCE_PROJECTION_KEY.name
    version = TEXT_EVIDENCE_PROJECTION_KEY.version
    source_class = PiEventSource
    output_class: type[BaseModel] = TextEvidence

    def project(self, source: PiEventSource, /) -> TextEvidence:
        event = source.event
        return TextEvidence(
            source_type="pi-event",
            source_id=source.name,
            content=event.content,
            metadata={
                "session_id": event.session_id,
                "event_id": event.event_id,
                "parent_id": event.parent_id,
                "event_type": event.event_type,
                "role": event.role,
            },
        )


class _PiEventDefinition:
    name = "pi-event"
    version = "1"
    input_class = PiEventInput
    source_class = PiEventSource
    projections: tuple[SourceProjection[PiEventSource], ...] = (_PiEventProjection(),)

    async def resolve(self, value: PiEventInput, /) -> PiEventSource:
        event = PiEventInput.model_validate(value.model_dump())
        identity = _event_identity(event.session_id, event.event_id)
        return PiEventSource(
            name=identity,
            source_id=identity,
            materialization=SourceMaterialization.CAPTURED,
            event=event,
        )

    async def read(self, source: PiEventSource, /) -> PiEventInput:
        return source.event.model_copy(deep=True)


PI_EVENT_SOURCE_DEFINITION: SourceDefinition[PiEventInput, PiEventSource, PiEventInput] = _PiEventDefinition()


class _Checkpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    imported: dict[str, str] = Field(default_factory=dict)


class PiSessionConnector:
    """Import unseen branch events; let ConnectorLifecycle commit durable progress."""

    name = "pi-session-history"
    version = "1"
    source_definitions = frozenset({"pi-event"})

    def __init__(self, path: str | Path, leaf_id: str | None = None) -> None:
        self._path = Path(path)
        self._leaf_id = leaf_id

    async def run(self, session: ConnectorRunSession, /) -> ConnectorRunCompletion:
        parsed = _parse_session(PiSessionInput(content=self._path.read_bytes(), leaf_id=self._leaf_id))
        checkpoint = _Checkpoint() if session.checkpoint is None else _Checkpoint.model_validate(session.checkpoint)
        # Validate even previously imported events on an unselected branch before any writes.
        digests: dict[str, str] = {}
        for event_id, record in parsed.records.items():
            identity = _event_identity(parsed.session_id, event_id)
            digest = _record_digest(record)
            digests[identity] = digest
            if identity in checkpoint.imported and checkpoint.imported[identity] != digest:
                raise ValueError("Pi imported event record was rewritten")  # noqa: TRY003
        imported = checkpoint.imported.copy()
        for event in parsed.events:
            identity = _event_identity(event.session_id, event.event_id)
            if identity in imported:
                continue
            outcome = await session.submit(identity, "pi-event", event)
            if outcome.status is not ConnectorSubmissionStatus.ACCEPTED:
                return ConnectorRunCompletion(status=ConnectorRunStatus.INCOMPLETE, checkpoint=session.checkpoint)
            imported[identity] = digests[identity]
        return ConnectorRunCompletion(
            status=ConnectorRunStatus.COMPLETE,
            checkpoint=_Checkpoint(imported=imported).model_dump(mode="json"),
        )
