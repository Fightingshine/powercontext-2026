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

"""HTTP scoring with bounded batches and stable, global rank selection."""

from __future__ import annotations

import math
from typing import cast

import httpx

from powercontext.builtin.artifacts.memory.models import MemoryHit
from powercontext.builtin.artifacts.memory.reranking import MemoryRerankDecision
from powercontext.builtin.inference import InferenceUsage


class HTTPMemoryReranker:
    def __init__(
        self,
        endpoint: str,
        *,
        client: httpx.AsyncClient,
        batch_size: int = 32,
        policy_id: str = "http-cross-encoder-v1",
    ) -> None:
        if type(batch_size) is not int or batch_size <= 0:
            raise ValueError("batch_size must be a positive integer")  # noqa: TRY003
        self.policy_id = policy_id
        self._endpoint = endpoint
        self._client = client
        self._batch_size = batch_size

    async def rerank(self, query: str, candidates: tuple[MemoryHit, ...], limit: int, /) -> MemoryRerankDecision:
        if not candidates or type(limit) is not int or not 1 <= limit <= len(candidates):
            raise ValueError("limit must be between one and the non-empty candidate count")  # noqa: TRY003
        scores: dict[int, float] = {}
        requests = 0
        for offset in range(0, len(candidates), self._batch_size):
            batch = [
                {"rank": offset + index + 1, "text": candidate.text}
                for index, candidate in enumerate(candidates[offset : offset + self._batch_size])
            ]
            # A redirect is a non-2xx failure, not another scoring request.
            response = await self._client.post(
                self._endpoint, json={"query": query, "candidates": batch}, follow_redirects=False
            )
            requests += 1
            response.raise_for_status()
            scores.update(_parse_scores(response.json(), set(range(offset + 1, offset + len(batch) + 1))))
        return MemoryRerankDecision(
            selected_ranks=tuple(sorted(scores, key=lambda rank: (-scores[rank], rank))[:limit]),
            usage=InferenceUsage(requests=requests),
        )


def _parse_scores(payload: object, expected: set[int]) -> dict[int, float]:
    if not isinstance(payload, dict) or set(payload) != {"scores"}:
        raise ValueError("Response must contain only a scores array")  # noqa: TRY003
    records = cast(dict[str, object], payload)["scores"]
    if not isinstance(records, list):
        raise ValueError("Response must contain a scores array")  # noqa: TRY003, TRY004 - wire contract
    scores: dict[int, float] = {}
    for record in records:
        if not isinstance(record, dict) or set(record) != {"rank", "score"}:
            raise ValueError("Score records must contain only rank and score")  # noqa: TRY003
        item = cast(dict[str, object], record)
        rank, score = item["rank"], item["score"]
        if type(rank) is not int or rank not in expected or rank in scores:
            raise ValueError("Response ranks must cover this batch exactly once")  # noqa: TRY003
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            raise ValueError("Scores must be finite numbers")  # noqa: TRY003, TRY004 - wire contract
        try:
            valid_score = math.isfinite(score)
        except OverflowError:
            valid_score = False
        if not valid_score:
            raise ValueError("Scores must be finite numbers")  # noqa: TRY003 - wire contract
        scores[rank] = score
    if set(scores) != expected:
        raise ValueError("Response is missing batch ranks")  # noqa: TRY003
    return scores
