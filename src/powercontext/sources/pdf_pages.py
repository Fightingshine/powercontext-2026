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

"""Full physical PDF pages and offline, citation-preserving financial retrieval."""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from itertools import zip_longest
from typing import Protocol

from pydantic import BaseModel, Field
from pypdf import PageObject, PdfReader
from pypdf.errors import PyPdfError
from pypdf.generic import ArrayObject, NullObject, StreamObject

from powercontext.builtin.artifacts.memory.models import MemoryCitation, MemoryHit
from powercontext.builtin.runtime.models import (
    GetMemoryEntryRequest,
    MemoryEntryRecord,
    MemorySearchPage,
    SearchMemoryRequest,
)
from powercontext.sources.definitions import SourceDefinition, SourceProjection
from powercontext.sources.models import Source, SourceMaterialization
from powercontext.sources.projections import TEXT_EVIDENCE_PROJECTION_KEY, TextEvidence


class PDFDocumentInput(BaseModel):
    """Original PDF bytes identified by the caller's document namespace."""

    document_id: str = Field(pattern=r"\S")
    content: bytes


class PDFPageInput(BaseModel):
    """Complete extracted text at one physical page of one immutable PDF revision."""

    document_id: str = Field(pattern=r"\S")
    document_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    page_number: int = Field(strict=True, ge=1)
    text: str


class PDFPageSource(Source):
    source_id: str
    page: PDFPageInput


def _extract_page(page: PageObject) -> str:
    contents = page.get("/Contents")
    if contents is not None:
        resolved = contents.get_object()
        if not isinstance(resolved, NullObject):
            streams = resolved if isinstance(resolved, ArrayObject) else (resolved,)
            if any(not isinstance(stream.get_object(), StreamObject) for stream in streams):
                raise ValueError("PDF page Contents must contain streams")  # noqa: TRY003
    return page.extract_text() or ""


def parse_pdf_document(value: PDFDocumentInput) -> tuple[PDFPageInput, ...]:
    """Extract every page atomically, including empty pages and readable permissions."""

    try:
        reader = PdfReader(io.BytesIO(value.content), strict=True)
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("PDF requires a non-empty password")  # noqa: TRY003
        texts = tuple(_extract_page(page) for page in reader.pages)
        if not texts:
            raise ValueError("PDF must contain at least one physical page")  # noqa: TRY003
    except (PyPdfError, OSError, TypeError, KeyError, IndexError, OverflowError, RecursionError) as error:
        raise ValueError("Cannot completely parse the PDF") from error  # noqa: TRY003
    digest = hashlib.sha256(value.content).hexdigest()
    return tuple(
        PDFPageInput(
            document_id=value.document_id,
            document_sha256=digest,
            page_number=index,
            text=text,
        )
        for index, text in enumerate(texts, 1)
    )


class _PDFPageProjection:
    name = TEXT_EVIDENCE_PROJECTION_KEY.name
    version = TEXT_EVIDENCE_PROJECTION_KEY.version
    source_class = PDFPageSource
    output_class: type[BaseModel] = TextEvidence

    def project(self, source: PDFPageSource, /) -> TextEvidence:
        page = source.page
        return TextEvidence(
            source_type="pdf-page",
            source_id=source.name,
            content=f"{page.document_id}\n{page.text}",
            metadata={
                "document_id": page.document_id,
                "document_sha256": page.document_sha256,
                "page_number": page.page_number,
            },
        )


class _PDFPageDefinition:
    name = "pdf-page"
    version = "1"
    input_class = PDFPageInput
    source_class = PDFPageSource
    projections: tuple[SourceProjection[PDFPageSource], ...] = (_PDFPageProjection(),)

    async def resolve(self, value: PDFPageInput, /) -> PDFPageSource:
        page = PDFPageInput.model_validate(value.model_dump())
        identity = json.dumps(
            [page.document_id, page.document_sha256, page.page_number], ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        source_id = f"pdf:{hashlib.sha256(identity).hexdigest()}"
        return PDFPageSource(
            name=source_id, source_id=source_id, materialization=SourceMaterialization.CAPTURED, page=page
        )

    async def read(self, source: PDFPageSource, /) -> PDFPageInput:
        return source.page.model_copy(deep=True)


PDF_PAGE_SOURCE_DEFINITION: SourceDefinition[PDFPageInput, PDFPageSource, PDFPageInput] = _PDFPageDefinition()


class _ScopedPDFMemory(Protocol):
    async def search(self, request: SearchMemoryRequest, /) -> MemorySearchPage: ...

    async def get(self, request: GetMemoryEntryRequest, /) -> MemoryEntryRecord: ...


_WORDS = re.compile(r"[^\W_]+", re.UNICODE)
_STOP_WORDS = frozenset([
    "a",
    "an",
    "the",
    "and",
    "or",
    "of",
    "to",
    "in",
    "on",
    "at",
    "by",
    "for",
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
    "has",
    "have",
    "had",
    "can",
    "could",
    "should",
    "would",
    "that",
    "this",
    "these",
    "those",
    "it",
    "its",
    "their",
    "our",
    "your",
    "any",
    "only",
    "then",
    "if",
    "not",
    "into",
    "about",
    "answer",
    "respond",
    "question",
    "give",
    "using",
    "use",
    "shown",
    "details",
    "assuming",
    "assume",
    "perspective",
    "analyst",
    "investment",
    "relying",
    "rely",
    "define",
    "calculate",
    "state",
    "explicitly",
    "directly",
    "reported",
    "report",
    "important",
    "materially",
    "primarily",
    "quantity",
    "fy",
    "fiscal",
    "year",
    "s",
    "profile",
    "useful",
    "metric",
    "company",
    "explain",
    "roughly",
    "reasonably",
    "healthy",
    "based",
    "provided",
    "information",
    "between",
    "round",
    "decimal",
    "places",
    "primary",
])

# Domain vocabulary only: no company, document, question or evidence-page identifiers.
_FINANCIAL_EXPANSIONS = (
    (
        frozenset({"geography", "geographies", "geographic", "regions"}),
        ("geographic segments", "international countries"),
    ),
    (
        frozenset({"legal", "lawsuit", "lawsuits", "litigation", "battles"}),
        ("legal proceedings", "litigation contingencies"),
    ),
    (frozenset({"ebitda", "income", "profit", "earnings"}), ("operating income", "consolidated income")),
    (frozenset({"ebitda", "depreciation", "amortization"}), ("depreciation amortization", "cash flows")),
    (
        frozenset({"capex", "capital", "intensive", "expenditure", "expenditures", "ppe", "ppne"}),
        ("capital expenditures", "property plant equipment", "investing activities"),
    ),
    (frozenset({"restructuring"}), ("restructuring charges", "income statement")),
    (frozenset({"revenue", "revenues", "sales", "margin"}), ("net revenue", "net sales")),
    (frozenset({"liquidity", "cash", "cashflow"}), ("cash flows", "cash equivalents")),
    (frozenset({"debt", "borrowings", "leverage"}), ("long term debt", "total debt")),
    (
        frozenset({"assets", "liabilities", "equity", "ratio", "inventory", "liquidity"}),
        ("balance sheet", "financial position"),
    ),
    (
        frozenset({"category", "categories", "segment", "segments", "products", "services"}),
        ("business segments", "segment revenues"),
    ),
    (
        frozenset({"customer", "customers", "concentration"}),
        ("major customers", "customer accounted", "significant portion revenues"),
    ),
    (
        frozenset({"acquired", "acquisitions", "acquisition"}),
        ("business combinations", "acquisitions purchase price"),
    ),
    (frozenset({"dividend", "dividends"}), ("dividends declared", "cash dividends")),
)

_FINANCIAL_ABBREVIATIONS = frozenset({
    "USD",
    "EPS",
    "EBITDA",
    "PPE",
    "ROA",
    "ROE",
    "CAGR",
    "GAAP",
    "IFRS",
    "SEC",
    "CEO",
    "CFO",
    "US",
    "UK",
})

_STATEMENT_HEADINGS = (
    (frozenset({"statement", "incom"}), "incom"),
    (frozenset({"statement", "cash", "flow"}), "cash"),
    (frozenset({"balanc", "sheet"}), "balanc"),
    (frozenset({"legal", "proceed"}), "legal"),
)


def _words(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    normalized = re.sub(r"\bfy(?=\d{4}\b)", "", normalized)
    return _WORDS.findall(normalized)


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        word = word[:-3] + "y"
    elif len(word) > 5 and word.endswith("ing"):
        word = word[:-3]
    elif len(word) > 4 and word.endswith("ed"):
        word = word[:-2]
    elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    return word[:-1] if len(word) > 4 and word.endswith("e") else word


def _query_plan(question: str) -> tuple[tuple[str, ...], dict[str, float]]:
    words = tuple(dict.fromkeys(word for word in _words(question) if word not in _STOP_WORDS))
    if not words:
        return (), {}
    queries = [" ".join(words)]
    weights = {_stem(word): 0.15 if word.isdecimal() else 1.0 for word in words}
    queries.extend(_owner_aliases(question))
    original = set(_words(question))
    for triggers, expansions in _FINANCIAL_EXPANSIONS:
        if not triggers.isdisjoint(original):
            for expansion in expansions:
                queries.append(expansion)
                for word in _words(expansion):
                    weights.setdefault(_stem(word), 0.45)
    return tuple(dict.fromkeys(queries)), weights


def _owner_aliases(question: str) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            word.casefold()
            for word in re.findall(r"\b[A-Z][a-zA-Z]{1,7}\b", question)
            if sum(character.isupper() for character in word) >= 2
            if word not in _FINANCIAL_ABBREVIATIONS and word != "FY"
        )
    )[:3]


def _document_queries(hits: Sequence[MemoryHit], question: str) -> dict[str, str]:
    """Recognize queried report owners from the stored document IDs, without a name catalog."""

    reports: dict[str, str] = {}
    owners: dict[str, str] = {}
    for hit in hits:
        label, separator, _body = hit.text.partition("\n")
        if not separator:
            continue
        owner_label = re.split(r"(?:19|20)\d{2}", label, maxsplit=1)[0]
        owner_words = _words(owner_label)
        owner = "".join(owner_words)
        if len(owner) < 2:
            continue
        owners[label] = owner
        pattern = r"\b" + r"[\W_]*".join(re.escape(character) for character in owner) + r"\b"
        initials = [word[0] for word in owner_words]
        acronym = r"\b" + r"(?:[\W_]*|\s*(?:n|and)\s*)".join(map(re.escape, initials)) + r"\b"
        if re.search(pattern, question, re.IGNORECASE) or (
            len(initials) > 1 and re.search(acronym, question, re.IGNORECASE)
        ):
            reports[label] = owner
    if not reports:
        reports = _associated_reports(hits, question, owners)
    if not reports:
        dated = _select_report_period(owners, question)
        if dated != owners:
            return dated
    return _select_report_period(reports, question)


def _associated_reports(hits: Sequence[MemoryHit], question: str, owners: dict[str, str]) -> dict[str, str]:
    """Infer an unknown acronym only from a strong association in stored text."""

    reports: dict[str, str] = {}
    for alias in _owner_aliases(question):
        counts = Counter(hit.text.partition("\n")[0] for hit in hits if alias in _words(hit.text.partition("\n")[2]))
        if counts:
            label, count = counts.most_common(1)[0]
            if count >= 2 and count >= 0.7 * counts.total() and label in owners:
                reports[label] = owners[label]
    return reports


def _select_report_period(reports: dict[str, str], question: str) -> dict[str, str]:
    kinds = [
        kind for kind in ("10k", "10q", "8k") if re.search(rf"\b{kind[:-1]}-?{kind[-1]}\b", question, re.IGNORECASE)
    ]
    typed = {label: owner for label, owner in reports.items() if any(kind in label.casefold() for kind in kinds)}
    return _select_report_year(typed or reports, question)


def _select_report_year(reports: dict[str, str], question: str) -> dict[str, str]:
    years = set(re.findall(r"\b(?:19|20)\d{2}\b", question))
    years.update(re.findall(r"\bfy\s*((?:19|20)\d{2})\b", question, re.IGNORECASE))
    years.update("20" + year for year in re.findall(r"\bfy\s*(\d{2})\b", question, re.IGNORECASE))
    # A current report normally contains the prior-year comparison. Select the
    # newest explicitly requested year when that report is actually available.
    for year in sorted(years, reverse=True):
        matching = {label: owner for label, owner in reports.items() if year in label}
        if matching:
            return matching
    return reports


def _statement_pages(ranked: Sequence[MemoryHit], weights: dict[str, float]) -> list[MemoryHit]:
    """Keep primary numeric statements alongside lexical narrative matches."""

    topics = (
        (
            {
                "income",
                "profit",
                "earnings",
                "revenue",
                "sales",
                "margin",
                "tax",
                "ratio",
                "turnover",
                "restructuring",
                "ebitda",
                "intensive",
            },
            r"statements?\s+of\s+(?:income|operations|earnings)",
        ),
        (
            {
                "assets",
                "liabilities",
                "equity",
                "balance",
                "inventory",
                "liquidity",
                "quick",
                "ratio",
                "roa",
                "roe",
                "intensive",
                "ppe",
                "ppne",
            },
            r"(?:balance\s+sheets?|statements?\s+of\s+financial\s+position)",
        ),
        (
            {
                "cash",
                "capex",
                "expenditures",
                "depreciation",
                "amortization",
                "dividends",
                "ebitda",
                "capital",
                "intensive",
            },
            r"statements?\s+of\s+cash\s+flows?",
        ),
        (
            {"category", "categories", "segment", "segments", "products", "services", "revenues"},
            r"(?:summary\s+of\s+)?(?:(?:business|operating|reportable)\s+)?segments?(?:\s+(?:data|information))?",
        ),
    )
    preferred: list[MemoryHit] = []
    for terms, pattern in topics:
        if weights.keys().isdisjoint(_stem(term) for term in terms):
            continue
        matched = [
            hit
            for hit in ranked
            if re.search(
                rf"(?im)^\s*(?:consolidated\s+)?{pattern}\s*$",
                "\n".join(hit.text.splitlines()[1:13]),
            )
        ]
        preferred.extend(matched[:2])
    return preferred


def _rank_pages(hits: Sequence[MemoryHit], weights: dict[str, float]) -> list[MemoryHit]:
    # The first line is source metadata, repeated on every page. Scoring it as
    # evidence lets company names and years outweigh the actual page content.
    bodies = [hit.text.partition("\n")[2] or hit.text for hit in hits]
    frequencies = [Counter(_stem(word) for word in _words(body)) for body in bodies]
    if not frequencies:
        return []
    lengths = [sum(counts.values()) for counts in frequencies]
    average = sum(lengths) / len(lengths) or 1.0
    document_counts = Counter(term for counts in frequencies for term in counts)
    inverse = {
        term: math.log1p((len(hits) - document_counts[term] + 0.5) / (document_counts[term] + 0.5)) for term in weights
    }
    scores: list[float] = []
    for body, counts, length in zip(bodies, frequencies, lengths, strict=True):
        normalization = 1.2 * (0.25 + 0.75 * length / average)
        score = sum(
            weight * inverse[term] * counts[term] * 2.2 / (counts[term] + normalization)
            for term, weight in weights.items()
            if counts[term]
        )
        heading = {_stem(word) for word in _words(body)[:80]}
        score += 0.35 * sum(weight * inverse[term] for term, weight in weights.items() if term in heading)
        title = {_stem(word) for word in _words(body)[:40]}
        score += sum(4.0 * weights.get(topic, 0.0) for terms, topic in _STATEMENT_HEADINGS if terms.issubset(title))
        scores.append(score)
    return [hits[index] for index in sorted(range(len(hits)), key=lambda index: (-scores[index], index))]


def _interleave_reports(hits: Sequence[MemoryHit], *, balance: bool) -> tuple[MemoryHit, ...]:
    """Keep each requested report represented when its period is ambiguous."""

    if not balance:
        return tuple(hits)
    reports: dict[str, list[MemoryHit]] = {}
    for hit in hits:
        reports.setdefault(hit.text.partition("\n")[0], []).append(hit)
    return tuple(hit for group in zip_longest(*reports.values()) for hit in group if hit is not None)


async def search_pdf_pages(memory: _ScopedPDFMemory, question: str, limit: int = 10) -> tuple[MemoryCitation, ...]:
    """Retrieve real scoped entries, rerank offline, and return distinct exact PDF pages."""

    if type(limit) is not int or limit < 1 or not isinstance(question, str) or not question.strip():
        raise ValueError("PDF search requires a non-empty question and positive integer limit")  # noqa: TRY003
    queries, weights = _query_plan(question)
    hits: dict[tuple[str, str, str, int], MemoryHit] = {}
    candidate_limit = min(256, max(64, limit * 6))
    for query in queries:
        page = await memory.search(SearchMemoryRequest(query=query, mode="fts", limit=candidate_limit))
        for hit in page.hits:
            key = (hit.entry_id, hit.entry_version_id, hit.memory_ref.artifact_id, hit.memory_ref.revision)
            hits.setdefault(key, hit)
    reports = _document_queries(tuple(hits.values()), question)
    # A report's pages can be far below a short global FTS pool when several
    # companies share financial vocabulary. Recall its real stored pages before
    # ranking, while retaining a bounded request through the scoped public API.
    # Analyzer v1 keeps underscores inside a token, so the exact stored ID
    # recalls table pages that never repeat their owner's name in the body.
    for query in reports:
        page = await memory.search(SearchMemoryRequest(query=query, mode="fts", limit=2048))
        for hit in page.hits:
            key = (hit.entry_id, hit.entry_version_id, hit.memory_ref.artifact_id, hit.memory_ref.revision)
            hits.setdefault(key, hit)
    candidates = tuple(hit for hit in hits.values() if not reports or hit.text.partition("\n")[0] in reports)
    scoped_question = question
    for owner in (*dict.fromkeys(reports.values()), *_owner_aliases(question)):
        pattern = r"\b" + r"[\W_]*".join(re.escape(character) for character in owner) + r"\b"
        scoped_question = re.sub(pattern, " ", scoped_question, flags=re.IGNORECASE)
    _queries, weights = _query_plan(scoped_question)
    ranked = _rank_pages(candidates, weights)
    citations: list[MemoryCitation] = []
    seen_pages: set[str] = set()
    intent = {_stem(word): 1.0 for word in _words(scoped_question) if word not in _STOP_WORDS}
    ordered = _interleave_reports((*_statement_pages(ranked, intent), *ranked), balance=len(reports) > 1)
    for hit in ordered:
        citation = MemoryCitation(
            memory_ref=hit.memory_ref, entry_id=hit.entry_id, entry_version_id=hit.entry_version_id
        )
        entry = (await memory.get(GetMemoryEntryRequest(citation=citation))).entry
        pages = {reference.source_id for reference in entry.sources if reference.source_type == "pdf-page"}
        if len(pages) != 1 or not pages.isdisjoint(seen_pages):
            continue
        seen_pages.update(pages)
        citations.append(citation)
        if len(citations) == limit:
            break
    return tuple(citations)
