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

"""HTTP reranker protocol boundaries and full-pool request accounting."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from powercontext.artifacts import ArtifactRef
from powercontext.builtin.artifacts.memory.http_reranker import HTTPMemoryReranker
from powercontext.builtin.artifacts.memory.models import MemoryHit


def _hit(rank: int) -> MemoryHit:
    return MemoryHit(
        memory_ref=ArtifactRef(family="memory", artifact_id="memory", revision=1),
        entry_id=f"entry-{rank}",
        entry_version_id=f"version-{rank}",
        text=f"Candidate {rank}: café 数据库",
        score=1.0 / rank,
        matched_by=("fts",),
    )


def test_full_candidate_pool_has_exact_request_budget_and_global_stable_order() -> None:
    candidates = tuple(_hit(rank) for rank in range(1, 174))
    sent_ranks: list[int] = []
    batch_sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert set(body) == {"query", "candidates"}
        assert body["query"] == "数据库 café"
        batch = body["candidates"]
        assert 1 <= len(batch) <= 7
        batch_sizes.append(len(batch))
        for item in batch:
            assert set(item) == {"rank", "text"}
            assert item["text"] == candidates[item["rank"] - 1].text
            sent_ranks.append(item["rank"])
        return httpx.Response(
            200,
            json={"scores": [{"rank": item["rank"], "score": item["rank"] % 11} for item in reversed(batch)]},
        )

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            reranker = HTTPMemoryReranker("https://reranker.invalid/score", client=client, batch_size=7)
            decision = await reranker.rerank("数据库 café", candidates, 10)
            assert not client.is_closed
        expected = tuple(sorted(range(1, 174), key=lambda rank: (-(rank % 11), rank))[:10])
        assert decision.selected_ranks == expected
        assert decision.usage.requests == 25
        assert batch_sizes == [7] * 24 + [5]
        assert sorted(sent_ranks) == list(range(1, 174))
        assert candidates == tuple(_hit(rank) for rank in range(1, 174))

    asyncio.run(scenario())


@pytest.mark.parametrize("status_code", [302, 400, 503])
def test_non_success_status_preserves_httpx_error(status_code: int) -> None:
    async def scenario() -> None:
        transport = httpx.MockTransport(lambda _: httpx.Response(status_code, text="service response"))
        async with httpx.AsyncClient(transport=transport) as client:
            reranker = HTTPMemoryReranker("https://reranker.invalid/score", client=client)
            with pytest.raises(httpx.HTTPStatusError) as error:
                await reranker.rerank("query", (_hit(1),), 1)
            assert error.value.response.status_code == status_code

    asyncio.run(scenario())


def test_malformed_json_fails_with_value_error() -> None:
    async def scenario() -> None:
        transport = httpx.MockTransport(lambda _: httpx.Response(200, content=b'{"scores":'))
        async with httpx.AsyncClient(transport=transport) as client:
            reranker = HTTPMemoryReranker("https://reranker.invalid/score", client=client)
            with pytest.raises(ValueError):
                await reranker.rerank("query", (_hit(1),), 1)

    asyncio.run(scenario())


def test_client_redirect_policy_cannot_add_hidden_requests() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/score":
            return httpx.Response(307, headers={"Location": "/redirected"})
        return httpx.Response(200, json={"scores": [{"rank": 1, "score": 0.9}]})

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
            reranker = HTTPMemoryReranker("https://reranker.invalid/score", client=client)
            with pytest.raises(httpx.HTTPStatusError) as error:
                await reranker.rerank("query", (_hit(1),), 1)
            assert error.value.response.status_code == 307
            assert len(seen) == 1
            assert not client.is_closed
            assert client.follow_redirects

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "payload",
    [
        {"scores": [{"rank": True, "score": 0.5}]},
        {"scores": [{"rank": 1.0, "score": 0.5}]},
        {"scores": [{"rank": 1, "score": True}]},
        {"scores": [{"rank": 1, "score": "0.5"}]},
        {"scores": [{"rank": 1, "score": 10**400}]},
        {"scores": {"rank": 1, "score": 0.5}},
    ],
)
def test_response_numbers_and_array_are_not_coerced(payload: object) -> None:
    async def scenario() -> None:
        transport = httpx.MockTransport(lambda _: httpx.Response(200, content=json.dumps(payload).encode()))
        async with httpx.AsyncClient(transport=transport) as client:
            reranker = HTTPMemoryReranker("https://reranker.invalid/score", client=client)
            with pytest.raises(ValueError):
                await reranker.rerank("query", (_hit(1),), 1)

    asyncio.run(scenario())
