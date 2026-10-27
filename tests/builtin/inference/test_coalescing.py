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

"""Shared work must survive late joins, cancellation and unrelated failures."""

from __future__ import annotations

import asyncio

import pytest

from powercontext.builtin.artifacts.memory import EmbeddingProfile
from powercontext.builtin.inference import EmbeddingResult, InferenceUsage, embed_query
from powercontext.builtin.inference.coalescing import CoalescingEmbeddingModel

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Metered:
    profile = EmbeddingProfile(profile_id="coalescing-regression", model="local", dimension=1)

    def __init__(self):
        self.calls = []

    async def embed(self, texts):
        self.calls.append(texts)
        return EmbeddingResult(
            vectors=tuple((float(len(text)),) for text in texts),
            usage=InferenceUsage(requests=2, input_tokens=7, output_tokens=0),
        )


async def test_late_join_shares_inflight_work_with_cache_disabled():
    started, release = asyncio.Event(), asyncio.Event()

    class Blocked(Metered):
        async def embed(self, texts):
            started.set()
            await release.wait()
            return await super().embed(texts)

    base = Blocked()
    model = CoalescingEmbeddingModel(base, coalesce_ms=0, cache_size=0)
    first = asyncio.create_task(model.embed(("shared", "shared")))
    await asyncio.wait_for(started.wait(), 2)
    late = asyncio.create_task(model.embed(("shared",)))
    await asyncio.sleep(0)
    release.set()
    one, two = await asyncio.wait_for(asyncio.gather(first, late), 2)
    assert one.vectors == ((6.0,), (6.0,))
    assert two.vectors == ((6.0,),)
    assert one.usage == two.usage == InferenceUsage(requests=2, input_tokens=7, output_tokens=0)
    assert base.calls == [("shared",)]
    await model.embed(("shared",))
    assert base.calls == [("shared",), ("shared",)]


async def test_usage_counts_distinct_batches_with_cached_and_repeated_inputs():
    base = Metered()
    model = CoalescingEmbeddingModel(base, max_batch_size=2, coalesce_ms=0)
    await model.embed(("cached",))
    result = await model.embed(("cached", "one", "two", "three", "one"))
    assert result.vectors == ((6.0,), (3.0,), (3.0,), (5.0,), (3.0,))
    assert result.usage == InferenceUsage(requests=4, input_tokens=14, output_tokens=0)
    cached = await model.embed(("three", "one", "two"))
    assert cached.usage.requests == 0
    assert len(base.calls) == 3


async def test_failed_batch_does_not_block_independent_success_and_can_retry():
    bad_started, release_bad = asyncio.Event(), asyncio.Event()

    class Partial(Metered):
        async def embed(self, texts):
            if texts == ("bad",) and not release_bad.is_set():
                bad_started.set()
                await release_bad.wait()
                raise RuntimeError("temporary")
            return await super().embed(texts)

    base = Partial()
    model = CoalescingEmbeddingModel(base, max_batch_size=1, coalesce_ms=0)
    bad = asyncio.create_task(model.embed(("bad",)))
    good = asyncio.create_task(model.embed(("good",)))
    await asyncio.wait_for(bad_started.wait(), 2)
    assert (await asyncio.wait_for(good, 2)).vectors == ((4.0,),)
    release_bad.set()
    with pytest.raises(RuntimeError, match="temporary"):
        await bad
    assert (await model.embed(("bad",))).vectors == ((3.0,),)
    await model.embed(("good",))
    assert base.calls == [("good",), ("bad",)]


@pytest.mark.parametrize("returned", [1, 3])
async def test_invalid_count_caches_no_prefix_and_all_inputs_are_retried(returned):
    class WrongCount(Metered):
        async def embed(self, texts):
            self.calls.append(texts)
            count = returned if len(self.calls) == 1 else len(texts)
            return EmbeddingResult(vectors=((1.0,),) * count)

    base = WrongCount()
    model = CoalescingEmbeddingModel(base, coalesce_ms=0)
    with pytest.raises(ValueError):
        await model.embed(("first", "second"))
    assert (await model.embed(("first", "second"))).vectors == ((1.0,), (1.0,))
    assert base.calls == [("first", "second"), ("first", "second")]


async def test_cancellation_during_window_preserves_the_surviving_caller():
    base = Metered()
    model = CoalescingEmbeddingModel(base, coalesce_ms=20)
    cancelled = asyncio.create_task(model.embed(("shared",)))
    survivor = asyncio.create_task(model.embed(("shared",)))
    await asyncio.sleep(0)
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    assert (await asyncio.wait_for(survivor, 2)).vectors == ((6.0,),)
    assert base.calls == [("shared",)]


@pytest.mark.parametrize("fails", [False, True])
async def test_all_callers_can_cancel_without_orphan_errors_or_poisoned_cache(fails):
    started, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()

    class Orphaned(Metered):
        async def embed(self, texts):
            self.calls.append(texts)
            started.set()
            await release.wait()
            finished.set()
            if fails and len(self.calls) == 1:
                raise RuntimeError("orphan")
            return EmbeddingResult(vectors=((1.0,),))

    loop = asyncio.get_running_loop()
    errors = []
    previous = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, context: errors.append(context))
    try:
        base = Orphaned()
        model = CoalescingEmbeddingModel(base, coalesce_ms=0)
        caller = asyncio.create_task(model.embed(("orphan",)))
        await asyncio.wait_for(started.wait(), 2)
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller
        release.set()
        await asyncio.wait_for(finished.wait(), 2)
        assert (await model.embed(("orphan",))).vectors == ((1.0,),)
        assert len(base.calls) == (2 if fails else 1)
        await asyncio.sleep(0)
        assert errors == []
    finally:
        loop.set_exception_handler(previous)


async def test_new_text_does_not_wait_for_an_unrelated_inflight_batch():
    started, release = asyncio.Event(), asyncio.Event()

    class Blocked(Metered):
        async def embed(self, texts):
            if texts == ("blocked",):
                started.set()
                await release.wait()
            return await super().embed(texts)

    model = CoalescingEmbeddingModel(Blocked(), coalesce_ms=0)
    blocked = asyncio.create_task(model.embed(("blocked",)))
    await asyncio.wait_for(started.wait(), 2)
    try:
        assert (await asyncio.wait_for(model.embed(("new",)), 2)).vectors == ((3.0,),)
    finally:
        release.set()
        await blocked


async def test_asymmetric_queries_keep_separate_vectors_and_share_the_lru_capacity():
    class Asymmetric(Metered):
        async def embed_query(self, texts):
            self.calls.append(("query", *texts))
            return EmbeddingResult(vectors=tuple((-1.0,) for _ in texts))

    base = Asymmetric()
    model = CoalescingEmbeddingModel(base, coalesce_ms=0, cache_size=2)
    assert model.profile is base.profile
    assert (await model.embed(("same",))).vectors == ((4.0,),)
    assert (await embed_query(model, ("same",))).vectors == ((-1.0,),)
    await model.embed(("same",))  # Document is now the most recently used key.
    await model.embed(("other",))
    await embed_query(model, ("same",))
    assert base.calls == [("same",), ("query", "same"), ("other",), ("query", "same")]


async def test_symmetric_queries_reuse_document_cache():
    base = Metered()
    model = CoalescingEmbeddingModel(base, coalesce_ms=0)
    await model.embed(("same",))
    result = await embed_query(model, ("same",))
    assert result.vectors == ((4.0,),)
    assert result.usage.requests == 0
    assert base.calls == [("same",)]
