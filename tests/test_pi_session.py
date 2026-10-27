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

"""Pi evidence fidelity and recovery through the persistent Runtime boundary."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from powercontext.builtin.persistence.sqlite import SQLiteConfig
from powercontext.builtin.runtime import (
    BuiltinConfig,
    BuiltinRuntime,
    CommitConnectorCheckpoint,
    SubmitSourceObservation,
    open_builtin_contexts,
    open_builtin_runtime,
)
from powercontext.builtin.scope import ScopeDraft
from powercontext.errors import ConnectorSubmissionRejectedError
from powercontext.sources import (
    ConnectorBinding,
    SourceDefinitionRegistry,
    manifest_for_definition,
    project_source_for_transport,
)
from powercontext.sources.connectors import ConnectorLifecycle, ConnectorRunStatus
from powercontext.sources.pi_session import (
    PI_EVENT_SOURCE_DEFINITION,
    PiEventInput,
    PiSessionConnector,
    PiSessionInput,
    parse_pi_session,
)
from powercontext.sources.projections import TEXT_EVIDENCE_PROJECTION_KEY


def _message(event_id: str, parent: str | None, text: str) -> dict[str, object]:
    return {"type": "message", "id": event_id, "parentId": parent, "message": {"role": "user", "content": text}}


def _archive(records: Sequence[Mapping[str, object]], session_id: str = "session") -> bytes:
    header = {"type": "session", "version": 3, "id": session_id}
    return ("\n".join(json.dumps(row, ensure_ascii=False) for row in [header, *records]) + "\n").encode()


class _RuntimeBridge:
    def __init__(self, runtime: BuiltinRuntime, failure: str | None) -> None:
        self.runtime = runtime
        self.failure = failure
        self.registry = SourceDefinitionRegistry((PI_EVENT_SOURCE_DEFINITION,))

    async def submit(self, binding, item_id, definition_name, value):
        assert isinstance(value, PiEventInput)
        assert definition_name == "pi-event"
        if value.event_id == "last" and self.failure:
            if self.failure == "raise":
                raise OSError("injected persistence failure")  # noqa: TRY003 - fault injection
            raise ConnectorSubmissionRejectedError("injected rejection")  # noqa: TRY003 - fault injection
        source = await self.registry.resolve(value)
        assert source.name == item_id
        receipt = await self.runtime.ingestion.submit(
            SubmitSourceObservation(
                scope_id=binding.scope_id,
                observation=project_source_for_transport(self.registry, source),
            )
        )
        return receipt.source_ref

    async def load(self, binding):
        return (await self.runtime.ingestion.checkpoint(binding)).checkpoint

    async def save(self, binding, checkpoint, *, expected):
        await self.runtime.ingestion.commit(
            CommitConnectorCheckpoint(binding=binding, checkpoint=checkpoint, expected=expected)
        )


async def _run(path: Path, *, leaf: str | None = None, failure: str | None = None):
    config = BuiltinConfig(database=SQLiteConfig(url=f"sqlite+aiosqlite:///{path.parent / 'pi.db'}"))
    async with open_builtin_runtime(config) as runtime:
        assert runtime.scopes is not None
        scope = await runtime.scopes.create(ScopeDraft(title="Pi", summary="Pi archive", idempotency_key="pi-import"))
        binding = ConnectorBinding(
            scope_id=scope.scope_id,
            binding_id="pi",
            connector_name="pi-session-history",
            connector_version="1",
        )
        await runtime.ingestion.register(manifest_for_definition(PI_EVENT_SOURCE_DEFINITION))
        bridge = _RuntimeBridge(runtime, failure)
        result = await ConnectorLifecycle(sink=bridge, checkpoints=bridge).run(PiSessionConnector(path, leaf), binding)
    async with open_builtin_contexts(config) as contexts:
        entries = await (await contexts.get(scope.scope_id)).sources.journal.entries()
    return result, entries


def test_unicode_line_separators_are_preserved_inside_visible_text() -> None:
    text = "first\u2028second\u2029third\u0085fourth"
    events = parse_pi_session(PiSessionInput(content=_archive([_message("root", None, text)])))
    assert events[0].content == f"user: {text}"
    message = events[0].record["message"]
    assert isinstance(message, dict)
    assert message["content"] == text


def test_tool_arguments_are_canonical_and_hidden_only_messages_are_skipped() -> None:
    records = [
        {
            "type": "message",
            "id": "hidden",
            "parentId": None,
            "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": "private"}]},
        },
        {
            "type": "message",
            "id": "call",
            "parentId": "hidden",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "  Read it  "},
                    {"type": "toolCall", "name": "read", "id": "c", "arguments": {"z": "中文", "a": [1, True]}},
                ],
            },
        },
    ]
    events = parse_pi_session(PiSessionInput(content=_archive(records)))
    assert len(events) == 1
    assert events[0].parent_id == "hidden"
    assert events[0].content == 'assistant:   Read it  \n[tool_call read c] {"a":[1,true],"z":"中文"}'
    assert events[0].record == records[1]


def test_identity_handles_long_ids_and_unambiguous_session_event_pairs() -> None:
    async def scenario() -> None:
        identities = []
        for session_id, event_id in [("a:b", "c"), ("a", "b:c"), ("会" * 300, "事" * 300)]:
            event = parse_pi_session(PiSessionInput(content=_archive([_message(event_id, None, "body")], session_id)))[
                0
            ]
            source = await PI_EVENT_SOURCE_DEFINITION.resolve(event)
            assert len(source.name) <= 256
            assert await PI_EVENT_SOURCE_DEFINITION.read(source) == event
            identities.append(source.name)
        assert len(set(identities)) == 3

    asyncio.run(scenario())


@pytest.mark.parametrize("failure", ["raise", "reject"])
def test_partial_failure_preserves_checkpoint_and_retries_idempotently(tmp_path: Path, failure: str) -> None:
    async def scenario() -> None:
        path = tmp_path / "session.jsonl"
        records = [_message("root", None, "root evidence")]
        path.write_bytes(_archive(records))
        first, _ = await _run(path)
        records.extend([_message("middle", "root", "middle evidence"), _message("last", "middle", "last evidence")])
        path.write_bytes(_archive(records))
        if failure == "raise":
            with pytest.raises(OSError, match="injected persistence failure"):
                await _run(path, failure=failure)
        else:
            incomplete, _ = await _run(path, failure=failure)
            assert incomplete.status is ConnectorRunStatus.INCOMPLETE
            assert incomplete.committed_checkpoint == first.committed_checkpoint
        retained, entries = await _run(path, leaf="root")
        assert retained.committed_checkpoint == first.committed_checkpoint
        assert len(entries) == 2
        recovered, entries = await _run(path)
        assert recovered.previous_checkpoint == first.committed_checkpoint
        assert len(recovered.items) == 2
        assert len(entries) == 3
        replay, entries = await _run(path)
        assert replay.items == () and len(entries) == 3

    asyncio.run(scenario())


def test_off_branch_record_rewrite_is_checked_before_new_branch_writes(tmp_path: Path) -> None:
    async def scenario() -> None:
        path = tmp_path / "session.jsonl"
        records = [_message("root", None, "root"), _message("left", "root", "left")]
        path.write_bytes(_archive(records))
        first, _ = await _run(path)
        records[1]["timestamp"] = "rewritten metadata"
        records.append(_message("right", "root", "right"))
        path.write_bytes(_archive(records))
        with pytest.raises(ValueError, match="rewritten"):
            await _run(path, leaf="right")
        del records[1]["timestamp"]
        path.write_bytes(_archive(records))
        stable, entries = await _run(path, leaf="left")
        assert stable.committed_checkpoint == first.committed_checkpoint
        assert len(entries) == 2
        added, entries = await _run(path, leaf="right")
        assert len(added.items) == 1 and len(entries) == 3

    asyncio.run(scenario())


def test_invalid_unselected_branch_is_rejected_before_any_ingestion(tmp_path: Path) -> None:
    async def scenario() -> None:
        path = tmp_path / "session.jsonl"
        records = [_message("root", None, "root"), _message("invalid", "missing", "invalid")]
        path.write_bytes(_archive(records))
        with pytest.raises(ValueError):
            await _run(path, leaf="root")
        path.write_bytes(_archive(records[:1]))
        first, entries = await _run(path)
        assert first.previous_checkpoint is None
        assert len(first.items) == 1 and len(entries) == 1

    asyncio.run(scenario())


def test_large_tool_result_retains_complete_source_after_restart(tmp_path: Path) -> None:
    async def scenario() -> None:
        path = tmp_path / "session.jsonl"
        output = "evidence 完整工具输出🙂\n" * 2000 + "END_完整证据"
        record = {
            "type": "message",
            "id": "tool",
            "parentId": None,
            "message": {
                "role": "toolResult",
                "toolName": "read",
                "toolCallId": "call",
                "content": [{"type": "text", "text": output}],
                "extra": {"exitCode": 0},
            },
        }
        path.write_bytes(_archive([record]))
        first, entries = await _run(path)
        observation = entries[0].source
        evidence = observation.projection(TEXT_EVIDENCE_PROJECTION_KEY)
        expected = f"toolResult: [tool_result read call] {output}"
        assert len(expected.encode()) > 8192
        assert evidence["content"] == expected
        assert observation.payload["event"]["record"] == record
        restarted, stored = await _run(path)
        assert restarted.items == ()
        assert restarted.committed_checkpoint == first.committed_checkpoint
        assert stored == entries

    asyncio.run(scenario())
