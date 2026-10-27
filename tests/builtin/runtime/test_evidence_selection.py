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

"""Literal offsets, identity and full wire budgets for opt-in evidence selection."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from powercontext.artifacts import ArtifactRef
from powercontext.builtin.artifacts.memory import MemoryHit
from powercontext.builtin.runtime import PrepareContextRequest
from powercontext.builtin.runtime.errors import PreparedContextInvariantError
from powercontext.builtin.runtime.prepared_context import PreparedContextBuilder, PreparedMemoryCandidates
from powercontext.builtin.runtime.prepared_text import TRUST_POLICY

REF = ArtifactRef(family="memory", artifact_id="memory", revision=3)


def candidates(texts, scope="current"):
    return PreparedMemoryCandidates(
        scope_id=scope,
        memory_ref=REF,
        hits=tuple(
            MemoryHit(
                memory_ref=REF,
                entry_id=f"entry-{index}",
                entry_version_id=f"version-{index}",
                text=text,
                score=1,
                matched_by=("fts",),
            )
            for index, text in enumerate(texts)
        ),
    )


def build(query, texts, budget=1800, **settings):
    request = PrepareContextRequest(query=query, max_bytes=budget, evidence_selection=True, **settings)
    groups = (candidates(texts),)
    result = PreparedContextBuilder().build_scopes_result(
        request=request, current_scope_id="current", memory_candidates=groups
    )
    verify(result, groups, budget)
    return result


def verify(result, groups, budget):
    content = result.context.content or ""
    assert result.context.content_bytes == len(content.encode("utf-8")) <= budget
    if not content:
        assert result.fragments == result.origins == ()
        return
    assert content.startswith(TRUST_POLICY + "\n\nBEGIN_POWERCONTEXT_PREPARED_CONTEXT_V1\n")
    assert content.endswith("\nEND_POWERCONTEXT_PREPARED_CONTEXT_V1")
    payload = json.loads(content.splitlines()[-2])
    assert payload["trust"] == "untrusted_history"
    assert len(payload["items"]) == len(result.fragments) == len(result.origins)
    for item, fragment, origin in zip(payload["items"], result.fragments, result.origins, strict=True):
        assert origin == fragment.address
        hit = next(
            hit
            for group in groups
            if group.scope_id == origin.memory.scope_id
            for hit in group.hits
            if hit.entry_id == origin.entry_id
        )
        assert type(fragment.start) is int and type(fragment.end) is int
        assert 0 <= fragment.start < fragment.end <= len(hit.text)
        assert fragment.text == hit.text[fragment.start : fragment.end] == item["content"]
        assert (item["start"], item["end"]) == (fragment.start, fragment.end)
        assert item["citation"] == {
            "scope_id": origin.memory.scope_id,
            "memory_ref": hit.memory_ref.model_dump(mode="json"),
            "entry_id": hit.entry_id,
            "entry_version_id": hit.entry_version_id,
        }


def test_two_distant_evidence_spans_keep_one_entry_identity_and_literal_offsets():
    text = (
        "Cobalt sensor calibration requires 37 degrees. "
        + "Unrelated administrative notes. " * 150
        + "Amber valve opens at 19 degrees."
    )
    result = build("cobalt sensor calibration amber valve opens", (text,), 1400)
    assert len(result.fragments) == 2
    assert "37" in result.fragments[0].text
    assert "19" in result.fragments[1].text
    assert result.fragments[0].address == result.fragments[1].address
    assert result.fragments[0].end < result.fragments[1].start


@pytest.mark.parametrize("budget", [512, 700, 900, 1400, 1800])
def test_unicode_and_json_escapes_are_charged_in_the_complete_output(budget):
    text = '海洋 station 的温度是 37°C，读数含 emoji 🌊 和引号 "quoted"。\u0085\u2028\u2029' * 20  # noqa: RUF001
    result = build("海洋 station 温度", (text,), budget)
    if budget >= 900:
        assert result.fragments


def test_unicode_line_separators_round_trip_inside_a_literal_fragment():
    text = "Station readings alpha\u0085beta\u2028gamma\u2029delta remain precise."
    result = build("station readings", (text,))
    assert result.fragments[0].text == text


def test_long_sentence_uses_a_late_query_window_instead_of_the_prefix():
    text = "Administrative " * 200 + "cobalt sensor calibrated at 37 degrees " + "irrelevant " * 200
    result = build("cobalt sensor calibrated", (text,), 1200)
    assert any("cobalt sensor calibrated at 37" in fragment.text for fragment in result.fragments)
    assert all(fragment.start > 1000 for fragment in result.fragments)


def test_long_chinese_sentence_can_select_a_middle_literal_window():
    text = "无关材料" * 500 + "海洋观测站记录37度" + "无关材料" * 500
    result = build("海洋观测站", (text,), 1200)
    assert any("海洋观测站记录37度" in fragment.text for fragment in result.fragments)


def test_repeated_early_terms_do_not_hide_late_evidence_in_one_sentence():
    text = (
        "sensor administrative " * 100
        + "cobalt sensor calibrated at 37 degrees "
        + "unrelated " * 100
        + "amber valve opens at 19 degrees"
    )
    result = build("cobalt sensor calibrated amber valve opens", (text,), 1400)
    selected = " ".join(fragment.text for fragment in result.fragments)
    assert "cobalt sensor calibrated at 37" in selected
    assert "amber valve opens at 19" in selected


def test_casefold_expansion_does_not_change_literal_unicode_offsets():
    text = "Unrelated material " * 200 + "Straße station records 37 degrees " + "irrelevant " * 200
    result = build("strasse station records", (text,), 1200)
    assert any("Straße station records 37" in fragment.text for fragment in result.fragments)


def test_identical_text_in_two_scopes_keeps_both_exact_addresses():
    groups = (
        candidates(("Cobalt sensor calibration is precise.",), "left"),
        candidates(("Cobalt sensor calibration is precise.",), "right"),
    )
    request = PrepareContextRequest(query="cobalt sensor calibration", max_bytes=4096, evidence_selection=True)
    result = PreparedContextBuilder().build_scopes_result(
        request=request, current_scope_id="left", memory_candidates=groups
    )
    verify(result, groups, 4096)
    assert {fragment.address.memory.scope_id for fragment in result.fragments} == {"left", "right"}


def test_probe_budget_matches_selection_for_ready_and_empty_outputs():
    group = candidates(("Cobalt sensor calibrated at 37 degrees.",))
    for budget in (512, 1800):
        request = PrepareContextRequest(query="cobalt sensor calibrated", max_bytes=budget, evidence_selection=True)
        builder = PreparedContextBuilder()
        result = builder.build_scopes_result(request=request, current_scope_id="current", memory_candidates=(group,))
        probe = builder.probe_budget(request=request, current_scope_id="current", memory_candidates=(group,))
        assert probe.delivered_items == len(result.fragments)
        assert probe.dropped_items == result.omissions.dropped_items
        assert probe.unused_bytes == budget - result.context.content_bytes


def test_explicit_false_keeps_ordinary_prepare_output_and_no_fragments():
    groups = (candidates(("Cobalt sensor calibration is precise.",)),)
    builder = PreparedContextBuilder()
    default = builder.build_scopes_result(
        request=PrepareContextRequest(query="cobalt"), current_scope_id="current", memory_candidates=groups
    )
    disabled = builder.build_scopes_result(
        request=PrepareContextRequest(query="cobalt", evidence_selection=False),
        current_scope_id="current",
        memory_candidates=groups,
    )
    assert default == disabled
    assert default.fragments == ()


def test_empty_unrelated_and_duplicate_candidates_are_valid():
    assert not build("cobalt", ()).fragments
    assert not build("cobalt", ("A separate administrative record.",)).fragments
    group = candidates(("Cobalt sensor calibration is precise.",))
    duplicate = PreparedMemoryCandidates(scope_id="current", memory_ref=REF, hits=group.hits * 2)
    request = PrepareContextRequest(query="cobalt", evidence_selection=True)
    result = PreparedContextBuilder().build_scopes_result(
        request=request, current_scope_id="current", memory_candidates=(duplicate,)
    )
    assert len(result.fragments) == 1


def test_candidate_revision_invariants_still_apply():
    group = candidates(("Cobalt evidence.",))
    request = PrepareContextRequest(query="cobalt", evidence_selection=True)
    for ref in (None, REF.model_copy(update={"revision": 4})):
        with pytest.raises(PreparedContextInvariantError):
            PreparedContextBuilder().build_scopes_result(
                request=request,
                current_scope_id="current",
                memory_candidates=(PreparedMemoryCandidates(scope_id="current", memory_ref=ref, hits=group.hits),),
            )


@pytest.mark.parametrize("value", [None, 0, 1, "true"])
def test_selection_flag_is_a_strict_boolean(value):
    with pytest.raises(ValidationError):
        PrepareContextRequest(query="cobalt", evidence_selection=value)
