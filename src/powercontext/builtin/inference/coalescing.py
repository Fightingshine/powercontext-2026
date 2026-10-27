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

"""Event-loop-local embedding coalescing and bounded successful-vector caching."""

from __future__ import annotations

import asyncio
import math
from collections import OrderedDict
from dataclasses import dataclass

from powercontext.builtin.inference.models import EmbeddingResult, EmbeddingVector, InferenceUsage
from powercontext.builtin.inference.protocols import EmbeddingModel, QueryEmbeddingModel

# Query and document vectors may differ even for exactly the same text.
_Key = tuple[bool, str]


@dataclass(eq=False, frozen=True, slots=True)
class _Batch:
    usage: InferenceUsage


@dataclass(frozen=True, slots=True)
class _Embedded:
    vector: EmbeddingVector
    batch: _Batch


def _observe_failure(future: asyncio.Future[_Embedded]) -> None:
    # Shared work continues even if every caller has gone away. Retrieve errors
    # in that case too; awaiting callers still receive the original exception.
    if not future.cancelled():
        future.exception()


class CoalescingEmbeddingModel:
    """Share pending embeddings and cache successful vectors in one event loop.

    Cancellation belongs to the caller, never to shared provider work. Usage
    describes each distinct provider batch a caller awaited, including batches
    shared with other callers. Cached vectors carry no new provider usage.
    """

    def __init__(
        self,
        model: EmbeddingModel,
        *,
        max_batch_size: int = 64,
        coalesce_ms: float = 5.0,
        cache_size: int = 1024,
    ) -> None:
        if type(max_batch_size) is not int or max_batch_size < 1:
            raise ValueError("max_batch_size must be a positive integer")  # noqa: TRY003
        if type(cache_size) is not int or cache_size < 0:
            raise ValueError("cache_size must be a nonnegative integer")  # noqa: TRY003
        if (
            isinstance(coalesce_ms, bool)
            or not isinstance(coalesce_ms, (int, float))
            or not math.isfinite(coalesce_ms)
            or coalesce_ms < 0
        ):
            raise ValueError("coalesce_ms must be finite and nonnegative")  # noqa: TRY003
        self.profile = model.profile
        self._model = model
        self._max_batch_size = max_batch_size
        self._delay = coalesce_ms / 1000
        self._cache_size = cache_size
        self._cache: OrderedDict[_Key, EmbeddingVector] = OrderedDict()
        self._pending: dict[_Key, asyncio.Future[_Embedded]] = {}
        self._queued: dict[_Key, asyncio.Future[_Embedded]] = {}
        self._flush_task: asyncio.Task[None] | None = None
        self._batches: set[asyncio.Task[None]] = set()

    async def embed(self, texts: tuple[str, ...], /) -> EmbeddingResult:
        """Return vectors in original order, sharing exact document text."""

        return await self._embed(texts, query=False)

    async def embed_query(self, texts: tuple[str, ...], /) -> EmbeddingResult:
        """Preserve asymmetric providers; symmetric queries share document work."""

        return await self._embed(texts, query=isinstance(self._model, QueryEmbeddingModel))

    async def _embed(self, texts: tuple[str, ...], *, query: bool) -> EmbeddingResult:
        vectors: dict[str, EmbeddingVector] = {}
        waiting: dict[str, asyncio.Future[_Embedded]] = {}
        loop = asyncio.get_running_loop()
        for text in dict.fromkeys(texts):
            key = (query, text)
            if key in self._cache:
                vectors[text] = self._cache[key]
                self._cache.move_to_end(key)
                continue
            future = self._pending.get(key)
            if future is None:
                future = loop.create_future()
                future.add_done_callback(_observe_failure)
                self._pending[key] = future
                self._queued[key] = future
            waiting[text] = future
        if self._queued and self._flush_task is None:
            self._flush_task = asyncio.create_task(self._flush())
        embedded = await asyncio.gather(*(asyncio.shield(future) for future in waiting.values()))
        batches = {item.batch for item in embedded}
        vectors.update((text, item.vector) for text, item in zip(waiting, embedded, strict=True))
        inputs = [batch.usage.input_tokens for batch in batches if batch.usage.input_tokens is not None]
        outputs = [batch.usage.output_tokens for batch in batches if batch.usage.output_tokens is not None]
        return EmbeddingResult(
            vectors=tuple(vectors[text] for text in texts),
            usage=InferenceUsage(
                requests=sum(batch.usage.requests for batch in batches),
                input_tokens=sum(inputs) if inputs else None,
                output_tokens=sum(outputs) if outputs else None,
            ),
        )

    async def _flush(self) -> None:
        try:
            # Even a zero window yields once so ready callers can join the batch.
            await asyncio.sleep(self._delay)
        except asyncio.CancelledError:
            for key, future in self._queued.items():
                future.cancel()
                self._pending.pop(key, None)
            self._queued.clear()
            raise
        finally:
            self._flush_task = None
        queued, self._queued = self._queued, {}
        for query in (False, True):
            keys = tuple(key for key in queued if key[0] == query)
            for start in range(0, len(keys), self._max_batch_size):
                batch_keys = keys[start : start + self._max_batch_size]
                task = asyncio.create_task(self._run_batch(batch_keys, tuple(queued[key] for key in batch_keys)))
                self._batches.add(task)
                task.add_done_callback(self._batches.discard)

    async def _run_batch(self, keys: tuple[_Key, ...], futures: tuple[asyncio.Future[_Embedded], ...]) -> None:
        try:
            texts = tuple(key[1] for key in keys)
            if keys[0][0] and isinstance(self._model, QueryEmbeddingModel):
                result = await self._model.embed_query(texts)
            else:
                result = await self._model.embed(texts)
            # Materialize before publishing anything: a bad count must fail the
            # entire batch without caching an apparently successful prefix.
            rows = tuple(zip(keys, futures, result.vectors, strict=True))
            batch = _Batch(result.usage)
            for key, future, vector in rows:
                if self._cache_size:
                    self._cache[key] = vector
                    self._cache.move_to_end(key)
                    while len(self._cache) > self._cache_size:
                        self._cache.popitem(last=False)
                future.set_result(_Embedded(vector, batch))
        except asyncio.CancelledError:
            for future in futures:
                future.cancel()
            raise
        except Exception as error:
            for future in futures:
                future.set_exception(error)
        finally:
            for key in keys:
                self._pending.pop(key, None)


__all__ = ["CoalescingEmbeddingModel"]
