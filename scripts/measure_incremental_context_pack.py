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

"""Supplemental 40-round measurement on the public QMSum meeting (not official scoring)."""

from __future__ import annotations

import argparse
import asyncio
import base64
import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

from powercontext.builtin.artifacts.memory import MemoryCandidateRequest, MemoryEntryInput
from powercontext.builtin.runtime import BuiltinConfig, CaptureSource, PrepareContextRequest, open_builtin_runtime
from powercontext.builtin.runtime.context_pack import ContextPack, ContextPackDelta, apply_context_pack_delta
from powercontext.builtin.scope import ScopeDraft
from powercontext.builtin.sources import ContentSource

MEETING_SHA256 = "911e56db0d8482f1e730bae0a8fcf0ab0095c94abb000ba0516e975fa6e48b31"


def _received_digest(items: tuple[bytes, ...]) -> str:
    unsigned = {
        "schema": "powercontext.context-pack.v1",
        "items": [base64.b64encode(item).decode("ascii") for item in items],
    }
    canonical = json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(canonical).hexdigest()


def _receive_wire(  # noqa: C901 - keep the independent wire contract auditable in one receiver
    wire: bytes, previous: tuple[bytes, ...] | None
) -> tuple[bytes, ...]:
    """An independent stdlib receiver: no ContextPack decoder or delta application."""
    payload = json.loads(wire)
    if wire != json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8"):
        raise ValueError("Sender did not produce canonical JSON")  # noqa: TRY003
    if previous is None:
        if set(payload) != {"schema", "items", "digest", "byte_count"}:
            raise ValueError("Unexpected full-pack fields")  # noqa: TRY003
        if payload["schema"] != "powercontext.context-pack.v1" or payload["byte_count"] != len(wire):
            raise ValueError("Full-pack schema or wire size mismatch")  # noqa: TRY003
        items = tuple(base64.b64decode(item, validate=True) for item in payload["items"])
        expected_digest = payload["digest"]
    else:
        if set(payload) != {"schema", "base_digest", "target_digest", "prefix_items", "appended"}:
            raise ValueError("Unexpected delta fields")  # noqa: TRY003
        if payload["schema"] != "powercontext.context-pack-delta.v1":
            raise ValueError("Unexpected delta schema")  # noqa: TRY003
        prefix = payload["prefix_items"]
        if type(prefix) is not int or not 0 <= prefix <= len(previous):
            raise ValueError("Invalid delta prefix")  # noqa: TRY003
        if payload["base_digest"] != _received_digest(previous):
            raise ValueError("Delta does not name the receiver's base")  # noqa: TRY003
        items = previous[:prefix] + tuple(base64.b64decode(item, validate=True) for item in payload["appended"])
        expected_digest = payload["target_digest"]
    if _received_digest(items) != expected_digest:
        raise ValueError("Receiver reconstructed a different target digest")  # noqa: TRY003
    for item in items:
        item.decode("utf-8")
    return items


class _CandidatePipeline:
    async def extract(self, request: MemoryCandidateRequest, /) -> tuple[MemoryEntryInput, ...]:
        return tuple(
            MemoryEntryInput(kind="conversation-turn", text=source.content, sources=(source,))
            for source in request.sources
            if isinstance(source, ContentSource)
        )


async def measure(data: bytes) -> dict[str, Any]:  # noqa: C901 - one auditable measurement sequence
    if hashlib.sha256(data).hexdigest() != MEETING_SHA256:
        raise ValueError("The meeting file must match the public provenance checksum")  # noqa: TRY003
    meeting = json.loads(data)
    turns = [
        (index, f"{turn['speaker']}: {turn['content']}")
        for index, turn in enumerate(meeting["meeting_transcripts"])
        if "remote" in turn["content"].lower()
    ][:9]
    if len(turns) != 9:
        raise ValueError("Expected nine original meeting turns")  # noqa: TRY003
    raw_full = incremental = full_pack_bytes = gzip_bytes = 0
    distinct: set[bytes] = set()
    received = None
    independent_items = None
    rows = []
    async with open_builtin_runtime(BuiltinConfig(), candidate_pipeline=_CandidatePipeline()) as runtime:
        if runtime.scopes is None:
            raise RuntimeError("Measurement requires Runtime scope management")  # noqa: TRY003
        scope = await runtime.scopes.create(
            ScopeDraft(
                title="QMSum measurement", summary="Public meeting bytes", idempotency_key="public-cost-sequence"
            )
        )
        sources, memory, context = (
            runtime.sources.for_scope(scope.scope_id),
            runtime.memory.for_scope(scope.scope_id),
            runtime.context.for_scope(scope.scope_id),
        )
        for index, text in turns[:8]:
            await sources.capture(CaptureSource(source_id=f"meeting-turn-{index}", content=text, metadata={}))
        while (await memory.flush()).processed:
            pass
        for round_index in range(40):
            if round_index == 10:
                index, text = turns[8]
                await sources.capture(CaptureSource(source_id=f"meeting-turn-{index}", content=text, metadata={}))
                while (await memory.flush()).processed:
                    pass
            query = "remote" if round_index < 20 else "six" if round_index < 30 else "experiences"
            request = PrepareContextRequest(query=query, max_bytes=8192)
            expected = (await context.prepare(request)).content
            if not expected:
                raise AssertionError("Every measured context must be non-empty")  # noqa: TRY003
            raw = expected.encode("utf-8")
            transmitted = await context.prepare_incremental(request, base_pack=received)
            wire = transmitted.to_bytes()
            if received is None:
                received = ContextPack.from_bytes(wire)
            else:
                received = apply_context_pack_delta(received, ContextPackDelta.from_bytes(wire))
            if b"".join(received.items) != raw:
                raise AssertionError("Independent serialized reconstruction differs from ordinary prepare")  # noqa: TRY003
            independent_items = _receive_wire(wire, independent_items)
            if b"".join(independent_items) != raw:
                raise AssertionError("The stdlib receiver disagrees with ordinary prepare")  # noqa: TRY003
            distinct.add(raw)
            raw_full += len(raw)
            incremental += len(wire)
            full_pack_bytes += len(ContextPack.from_content(expected).to_bytes())
            gzip_bytes += len(gzip.compress(raw, compresslevel=9, mtime=0))
            rows.append({"round": round_index + 1, "query": query, "raw_bytes": len(raw), "wire_bytes": len(wire)})
    if len(distinct) < 4:
        raise AssertionError("Measurement must exercise at least four distinct contexts")  # noqa: TRY003
    return {
        "kind": "supplemental_local_observation_not_official_workload",
        "meeting_sha256": MEETING_SHA256,
        "turn_indices": [index for index, text in turns],
        "initial_turns": 8,
        "rounds": 40,
        "distinct_contexts": len(distinct),
        "independent_stdlib_receiver": True,
        "reconstructed_rounds": len(rows),
        "cost_threshold_met": 1 - incremental / raw_full >= 0.45,
        "raw_full_bytes": raw_full,
        "incremental_bytes": incremental,
        "full_v1_pack_bytes": full_pack_bytes,
        "independent_gzip_bytes": gzip_bytes,
        "saving_vs_raw": 1 - incremental / raw_full,
        "saving_vs_full_v1_pack": 1 - incremental / full_pack_bytes,
        "saving_vs_independent_gzip": 1 - incremental / gzip_bytes,
        "rows": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("meeting", type=Path)
    print(json.dumps(asyncio.run(measure(parser.parse_args().meeting.read_bytes())), ensure_ascii=False, indent=2))
