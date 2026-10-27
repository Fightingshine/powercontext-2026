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
import zlib
from collections import Counter
from collections.abc import Sequence
from typing import Protocol

from pydantic import BaseModel, Field
from pypdf import PageObject, PdfReader
from pypdf.errors import PyPdfError
from pypdf.filters import decode_stream_data
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NullObject, PdfObject, StreamObject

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


def _validate_stream(stream: StreamObject) -> None:
    """Reject incomplete compression before pypdf can recover it as empty text."""

    filters = stream.get("/Filter", NullObject()).get_object()
    if isinstance(filters, NullObject):
        return
    filters = tuple(filters) if isinstance(filters, ArrayObject) else (filters,)
    parameters = stream.get("/DecodeParms", NullObject()).get_object()
    if isinstance(parameters, NullObject):
        parameters = (NullObject(),) * len(filters)
    else:
        parameters = tuple(parameters) if isinstance(parameters, ArrayObject) else (parameters,)
    if len(filters) != len(parameters):
        raise ValueError("PDF filters and decoding parameters must align")  # noqa: TRY003
    # Use the base class's public accessor for encoded bytes, without invoking
    # EncodedStreamObject's forgiving decoder or changing its shared cache.
    data = StreamObject.get_data(stream)
    for filter_name, params in zip(filters, parameters, strict=True):
        filter_name = filter_name.get_object()
        if filter_name in ("/FlateDecode", "/Fl"):
            decoder = zlib.decompressobj()
            pending = data
            while pending and not decoder.eof:
                decoder.decompress(pending, 65536)
                pending = decoder.unconsumed_tail
            if not decoder.eof:
                raise ValueError("Incomplete PDF compressed stream")  # noqa: TRY003
        stage = StreamObject()
        stage.update(stream)
        stage[NameObject("/Filter")] = filter_name
        stage[NameObject("/DecodeParms")] = params.get_object()
        stage.set_data(data)
        data = decode_stream_data(stage)


def _validate_streams(value: PdfObject, seen: set[int]) -> None:
    """Validate page resources too, since text may live in forms or font maps."""

    resolved = value.get_object()
    if not isinstance(resolved, (DictionaryObject, ArrayObject)) or id(resolved) in seen:
        return
    seen.add(id(resolved))
    if isinstance(resolved, StreamObject):
        # Image decoding is not part of text extraction or this non-OCR task.
        if resolved.get("/Subtype") == "/Image":
            return
        _validate_stream(resolved)
    if isinstance(resolved, DictionaryObject):
        for key, child in resolved.items():
            if key != "/Parent":
                _validate_streams(child, seen)
    else:
        for child in resolved:
            _validate_streams(child, seen)


def _extract_page(page: PageObject, seen: set[int]) -> str:
    contents = page.get("/Contents")
    if contents is not None:
        resolved = contents.get_object()
        if not isinstance(resolved, NullObject):
            streams = resolved if isinstance(resolved, ArrayObject) else (resolved,)
            if any(not isinstance(stream.get_object(), StreamObject) for stream in streams):
                raise ValueError("PDF page Contents must contain streams")  # noqa: TRY003
    _validate_streams(page, seen)
    return page.extract_text() or ""


def parse_pdf_document(value: PDFDocumentInput) -> tuple[PDFPageInput, ...]:
    """Extract every page atomically, including empty pages and readable permissions."""

    try:
        reader = PdfReader(io.BytesIO(value.content), strict=True)
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("PDF requires a non-empty password")  # noqa: TRY003
        seen: set[int] = set()
        texts = tuple(_extract_page(page, seen) for page in reader.pages)
        if not texts:
            raise ValueError("PDF must contain at least one physical page")  # noqa: TRY003
    except (
        PyPdfError,
        OSError,
        TypeError,
        KeyError,
        IndexError,
        OverflowError,
        RecursionError,
        NotImplementedError,
        zlib.error,
    ) as error:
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
    (frozenset({"cogs", "dpo", "dio"}), ("cost of sales", "accounts payable")),
    (frozenset({"ebitda", "depreciation", "amortization"}), ("depreciation amortization", "cash flows")),
    (frozenset({"capex", "expenditure", "expenditures"}), ("capital expenditures", "investing activities")),
    (
        frozenset({"intensive", "intensity"}),
        ("property plant equipment", "capital expenditures", "net sales"),
    ),
    (
        frozenset({"growth", "organic", "acquisitions", "divestitures"}),
        ("organic sales", "acquisitions divestitures"),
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
)

_FINANCIAL_ABBREVIATIONS = frozenset({
    "USD",
    "EPS",
    "EBITDA",
    "PPE",
    "ROA",
    "ROE",
    "CAGR",
    "COGS",
    "DPO",
    "DSO",
    "DIO",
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
            for word in re.findall(r"\b[A-Z]{2,8}\b", question)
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
        owner = re.split(r"(?:19|20)\d{2}", label, maxsplit=1)[0]
        owner = "".join(_words(owner))
        if len(owner) < 2:
            continue
        owners[label] = owner
        pattern = r"\b" + r"[\W_]*".join(re.escape(character) for character in owner) + r"\b"
        if re.search(pattern, question, re.IGNORECASE):
            reports[label] = owner
    if not reports:
        reports = _infer_alias_reports(hits, question, owners)
    return _select_reporting_period(reports, question)


def _infer_alias_reports(hits: Sequence[MemoryHit], question: str, owners: dict[str, str]) -> dict[str, str]:
    """Infer an acronym's owner across that owner's different reporting periods."""

    reports: dict[str, str] = {}
    # An acronym need not resemble the document ID. Infer its owner only
    # when the retrieved text overwhelmingly associates it with one owner.
    for alias in _owner_aliases(question):
        counts = Counter(hit.text.partition("\n")[0] for hit in hits if alias in _words(hit.text.partition("\n")[2]))
        owner_counts = Counter()
        for label, count in counts.items():
            if label in owners:
                owner_counts[owners[label]] += count
        if owner_counts:
            owner, count = owner_counts.most_common(1)[0]
            if count >= 2 and count >= 0.7 * counts.total():
                reports.update({label: owner for label in counts if owners.get(label) == owner})
    return reports


def _select_reporting_period(reports: dict[str, str], question: str) -> dict[str, str]:
    """Prefer the requested report period within each recognized owner's reports."""

    # One owner's reports share vocabulary and statement titles across years.
    # Use the latest explicitly requested reporting year when it is available;
    # leave an owner's reports intact when none matches the question's years.
    requested = set(re.findall(r"(?:19|20)\d{2}", question))
    years = {label: year[0] for label in reports if (year := re.search(r"(?:19|20)\d{2}", label))}
    preferred = {}
    for owner in set(reports.values()):
        matching = [year for label, year in years.items() if reports[label] == owner and year in requested]
        if matching:
            preferred[owner] = max(matching)
    return {
        label: owner
        for label, owner in reports.items()
        if owner not in preferred or years.get(label) == preferred[owner]
    }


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
                "cogs",
                "restructuring",
                "ebitda",
                "intensive",
                "intensity",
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
                "intensity",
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
                "intensive",
                "intensity",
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
                rf"(?im)^\s*(?:consolidated\s+)?{pattern}(?=\s*(?:$|\(|:))",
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
    for hit in (*_statement_pages(ranked, weights), *ranked):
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
