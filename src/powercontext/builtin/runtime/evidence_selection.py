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

"""Query-driven sentence scoring over literal, already-recalled Memory bodies."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

_TOKENS = re.compile(r"[a-z]+|\d+|[\u3400-\u9fff]", re.IGNORECASE)
_BOUNDARY = re.compile(r"[.!?][\"'”’\)\]]*(?=\s|$)|[。！？]|\n+")  # noqa: RUF001
_STOP = frozenset([
    "a",
    "an",
    "the",
    "and",
    "or",
    "for",
    "of",
    "to",
    "in",
    "on",
    "at",
    "by",
    "from",
    "with",
    "as",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "what",
    "which",
    "who",
    "how",
    "why",
    "when",
    "where",
    "do",
    "does",
    "did",
    "can",
    "could",
    "should",
    "would",
    "this",
    "that",
    "these",
    "those",
    "it",
    "its",
    "we",
    "our",
    "they",
    "their",
    "i",
    "you",
    "your",
    "show",
    "shows",
    "study",
    "studies",
])


def _term(value: str) -> str:
    if value.isascii() and value.isalpha():
        if len(value) > 5 and value.endswith("ies"):
            return value[:-3] + "y"
        for suffix in ("ing", "ed", "es", "s"):
            if len(value) > len(suffix) + 3 and value.endswith(suffix):
                return value[: -len(suffix)]
    return value


def _terms(text: str) -> tuple[str, ...]:
    return tuple(_term(token) for token in _TOKENS.findall(text.casefold()) if token not in _STOP)


@dataclass(frozen=True)
class EvidenceSentence:
    """An original character interval, not a rewritten or normalized string."""

    document: int
    start: int
    end: int
    score: float
    terms: frozenset[str]


def _sentences(text: str) -> tuple[tuple[int, int], ...]:
    ranges = []
    start = 0
    for end in (*[match.end() for match in _BOUNDARY.finditer(text)], len(text)):
        left, right = start, end
        while left < right and text[left].isspace():
            left += 1
        while right > left and text[right - 1].isspace():
            right -= 1
        if left < right:
            ranges.append((left, right))
        start = end
    return tuple(ranges)


def score_evidence(query: str, texts: Sequence[str]) -> tuple[EvidenceSentence, ...]:
    """Scan every body, weighting rare query terms and neighboring query pairs.

    Returned sentence coordinates always address the original string. The
    normalized terms are only scoring features and never become evidence.
    """

    query_terms = _terms(query)
    wanted = frozenset(query_terms)
    document_terms = [frozenset(_terms(text)) for text in texts]
    weights = {
        term: 1 + math.log(1 + (len(texts) + 0.5) / (sum(term in terms for terms in document_terms) + 0.5))
        for term in sorted(wanted)
    }
    pairs = set(pairwise(query_terms))
    total_weight = sum(weights.values()) or 1
    scored = []
    for document, text in enumerate(texts):
        seen = set()
        rows = []
        for start, end in _sentences(text):
            literal = text[start:end]
            if literal in seen:
                continue
            seen.add(literal)
            tokens = _terms(literal)
            counts = Counter(tokens)
            matched = wanted & counts.keys()
            coverage = sum(weights[term] for term in matched) / total_weight
            lexical = sum(
                weights[term] * counts[term] * 2.2 / (counts[term] + 1.2 * (0.5 + len(tokens) / 60))
                for term in sorted(matched)
            )
            phrase = len(pairs & set(pairwise(tokens)))
            score = lexical * (0.5 + coverage) + phrase * 1.5
            rows.append(EvidenceSentence(document, start, end, score, frozenset(matched)))
        best = max((row.score for row in rows), default=0)
        # Zero-match sentences can provide context, but the packer only accepts
        # them next to an already selected, query-matching sentence.
        scored.extend(
            EvidenceSentence(row.document, row.start, row.end, row.score or best * 0.15, row.terms) for row in rows
        )
    return tuple(scored)


def focused_ranges(sentence: EvidenceSentence, text: str) -> tuple[EvidenceSentence, ...]:
    """Offer word-aligned literal windows when a complete sentence cannot fit."""

    positions: dict[str, list[int]] = {}
    for match in _TOKENS.finditer(text, sentence.start, sentence.end):
        term = _term(match.group().casefold())
        if term in sentence.terms:
            positions.setdefault(term, []).append(match.start())
    # Repeated early terms must not hide a rarer term near the end of a body.
    anchors = [
        position
        for term in sorted(positions, key=lambda term: (len(positions[term]), term))
        for position in (positions[term][0], positions[term][-1])
    ]
    ranges = set()
    for anchor in anchors[:32]:
        for width in (64, 128, 256, 512):
            start = max(sentence.start, anchor - width // 3)
            end = min(sentence.end, start + width)
            while start < anchor and start > sentence.start and text[start - 1].isascii() and text[start - 1].isalnum():
                start += 1
            while (
                end > start
                and end < sentence.end
                and text[end - 1].isascii()
                and text[end - 1].isalnum()
                and text[end].isalnum()
            ):
                end -= 1
            if start < end:
                ranges.add((start, end))
    weights = {
        term: 1 + math.log(1 + (sentence.end - sentence.start) / max(1, len(positions.get(term, ()))))
        for term in sorted(sentence.terms)
    }
    total_weight = sum(weights.values()) or 1
    focused = []
    for start, end in sorted(ranges):
        matched = frozenset(_terms(text[start:end])) & sentence.terms
        coverage = sum(weights[term] for term in sorted(matched)) / total_weight
        score = sentence.score * 0.45 * coverage * ((end - start) / (sentence.end - sentence.start)) ** 0.15
        focused.append(EvidenceSentence(sentence.document, start, end, score, matched))
    return tuple(focused)


__all__ = ["EvidenceSentence", "focused_ranges", "score_evidence"]
