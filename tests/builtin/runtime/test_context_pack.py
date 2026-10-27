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

"""Protocol boundaries beyond the published acceptance examples."""

import json

import pytest

from powercontext.builtin.runtime.context_pack import (
    ContextPack,
    ContextPackDelta,
    ContextPackError,
    apply_context_pack_delta,
)


@pytest.mark.parametrize("text", ["", "a" * 1200, "海洋🌊\r\n" * 180, "e\u0301 café\n" * 90])
@pytest.mark.parametrize("bound", [4, 7, 512])
def test_multibyte_chunks_stay_bounded_and_reconstruct_independently(text, bound):
    pack = ContextPack.from_content(text, chunk_bytes=bound)
    assert all(len(item) <= bound and item.decode("utf-8") for item in pack.items)
    assert ContextPack.from_bytes(pack.to_bytes()) == pack
    assert b"".join(pack.items).decode("utf-8") == text
    target = ContextPack.from_content(text + "尾", chunk_bytes=bound)
    delta = ContextPackDelta.from_bytes(ContextPackDelta.between(pack, target).to_bytes())
    assert apply_context_pack_delta(ContextPack.from_bytes(pack.to_bytes()), delta) == target


@pytest.mark.parametrize("value", [True, 1.0, -1, 0, "7"])
def test_chunk_limit_rejects_coercion(value):
    with pytest.raises(ContextPackError):
        ContextPack.from_content("hello", chunk_bytes=value)


def test_decoders_reject_duplicate_fields_and_bad_base64():
    pack = ContextPack.build((b"a",))
    payload = json.loads(pack.to_bytes())
    duplicate = pack.to_bytes().replace(b'"byte_count":', b'"byte_count":0,"byte_count":')
    with pytest.raises(ContextPackError):
        ContextPack.from_bytes(duplicate)
    for invalid in ("YQ", "YQ==\n", "YR==", "!!!!", "/w=="):
        with pytest.raises(ContextPackError):
            ContextPack.from_bytes(json.dumps({**payload, "items": [invalid]}).encode())


def test_prepare_incremental_supports_ordinary_empty_results():
    import asyncio

    from powercontext.builtin.runtime import BuiltinConfig, PrepareContextRequest, open_builtin_runtime
    from powercontext.builtin.scope import ScopeDraft

    async def scenario():
        async with open_builtin_runtime(BuiltinConfig()) as runtime:
            assert runtime.scopes is not None
            scope = await runtime.scopes.create(
                ScopeDraft(title="Empty", summary="Empty context", idempotency_key="empty-pack")
            )
            context = runtime.context.for_scope(scope.scope_id)
            request = PrepareContextRequest(query="nothing", max_bytes=4096)
            full = await context.prepare_incremental(request)
            assert isinstance(full, ContextPack)
            assert full.items == ()
            delta = await context.prepare_incremental(request, base_pack=full)
            assert apply_context_pack_delta(full, ContextPackDelta.from_bytes(delta.to_bytes())).items == ()

    asyncio.run(scenario())


@pytest.mark.parametrize("use_base", [False, True])
def test_incremental_prepare_preserves_scope_authorization(use_base):
    import asyncio

    from powercontext.builtin.runtime import BuiltinConfig, PrepareContextRequest, open_builtin_runtime
    from powercontext.builtin.scope import ScopeDraft

    async def scenario():
        async with open_builtin_runtime(BuiltinConfig()) as runtime:
            assert runtime.scopes is not None
            shared = await runtime.scopes.create(
                ScopeDraft(title="Shared", summary="Referenced scope", idempotency_key="pack-shared")
            )
            scope = await runtime.scopes.create(
                ScopeDraft(
                    title="Reader",
                    summary="Reader scope",
                    idempotency_key="pack-reader",
                    context_references=(shared.scope_id,),
                )
            )
            context = runtime.context.for_scope(scope.scope_id)
            base = ContextPack.build(()) if use_base else None
            request = PrepareContextRequest(query="nothing", max_bytes=4096)
            observed = []

            async def allowed(scope_ids):
                observed.append(scope_ids)

            result = await context.prepare_incremental(request, base_pack=base, authorize_scopes=allowed)
            assert observed == [(scope.scope_id, shared.scope_id)]
            assert isinstance(result, ContextPackDelta if use_base else ContextPack)

            async def denied(scope_ids):
                assert scope_ids == (scope.scope_id, shared.scope_id)
                raise PermissionError("access denied")  # noqa: TRY003 - authorization failure

            with pytest.raises(PermissionError, match="access denied"):
                await context.prepare_incremental(request, base_pack=base, authorize_scopes=denied)

    asyncio.run(scenario())
