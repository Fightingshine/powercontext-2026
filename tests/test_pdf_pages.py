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

"""PDF page fidelity, malformed input, and real scoped citation retrieval."""

from __future__ import annotations

import asyncio
import hashlib
import io
from collections.abc import Sequence
from pathlib import Path
from typing import Never

import pytest
from pypdf import PdfWriter
from pypdf.generic import ContentStream, DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from powercontext.builtin.artifacts.memory import MemoryEntryInput
from powercontext.builtin.artifacts.memory.errors import InvalidMemoryCandidateError
from powercontext.builtin.persistence.sqlite import SQLiteConfig
from powercontext.builtin.runtime import (
    BuiltinConfig,
    GetMemoryEntryRequest,
    RememberMemoryRequest,
    SubmitSourceObservation,
    open_builtin_runtime,
)
from powercontext.builtin.scope import ScopeDraft
from powercontext.sources import SourceDefinitionRegistry, manifest_for_definition, project_source_for_transport
from powercontext.sources.pdf_pages import (
    PDF_PAGE_SOURCE_DEFINITION,
    PDFDocumentInput,
    PDFPageInput,
    parse_pdf_document,
    search_pdf_pages,
)
from powercontext.sources.projections import TEXT_EVIDENCE_PROJECTION_KEY


def _writer(texts: Sequence[str | None]) -> PdfWriter:
    writer = PdfWriter()
    for text in texts:
        page = writer.add_blank_page(width=612, height=792)
        if text is None:
            continue
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
        })
        commands = ["BT /F1 12 Tf 36 720 Td"]
        for index, line in enumerate(text.split("\n")):
            if index:
                commands.append("0 -16 Td")
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            commands.append(f"({escaped}) Tj")
        commands.append("ET")
        stream = DecodedStreamObject()
        stream.set_data("\n".join(commands).encode("ascii"))
        page.replace_contents(ContentStream(stream, writer))
    return writer


def _bytes(writer: PdfWriter) -> bytes:
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_text_tables_and_blank_pages_keep_their_physical_boundaries() -> None:
    raw = _bytes(_writer(["Income statement\nRevenue 1,200\nExpenses (800)", None, "Cash flows\nCapex 120"]))
    pages = parse_pdf_document(PDFDocumentInput(document_id="ACME_2024", content=raw))
    assert [page.page_number for page in pages] == [1, 2, 3]
    assert "Revenue 1,200" in pages[0].text and "Expenses (800)" in pages[0].text
    assert pages[1].text == ""
    assert "Capex 120" in pages[2].text and "Revenue" not in pages[2].text
    assert {page.document_sha256 for page in pages} == {hashlib.sha256(raw).hexdigest()}


def test_non_empty_password_is_rejected() -> None:
    writer = _writer(["Protected evidence"])
    writer.encrypt(user_password="required", owner_password="owner")  # noqa: S106 - synthetic encrypted fixture
    with pytest.raises(ValueError):
        parse_pdf_document(PDFDocumentInput(document_id="protected", content=_bytes(writer)))


def test_corrupt_later_page_fails_instead_of_returning_a_partial_document() -> None:
    writer = _writer(["First page is readable", "Second page"])
    writer.pages[1][NameObject("/Contents")] = NumberObject(42)
    with pytest.raises(ValueError):
        parse_pdf_document(PDFDocumentInput(document_id="broken", content=_bytes(writer)))


@pytest.mark.parametrize(
    "updates",
    [
        {"document_id": " \t"},
        {"document_sha256": "A" * 64},
        {"document_sha256": "a" * 63},
        {"page_number": 0},
        {"page_number": True},
        {"page_number": 1.0},
    ],
)
def test_invalid_page_identity_is_rejected(updates: dict[str, object]) -> None:
    data = {"document_id": "doc", "document_sha256": "a" * 64, "page_number": 1, "text": "text"}
    with pytest.raises(ValueError):
        PDFPageInput.model_validate(data | updates)


def test_source_identity_includes_document_revision_and_physical_page() -> None:
    async def scenario() -> None:
        registry = SourceDefinitionRegistry((PDF_PAGE_SOURCE_DEFINITION,))
        common = {"document_id": "报表:/" * 300, "document_sha256": "a" * 64, "page_number": 1, "text": "123"}
        inputs = [
            PDFPageInput.model_validate(common),
            PDFPageInput.model_validate(common | {"document_sha256": "b" * 64}),
            PDFPageInput.model_validate(common | {"page_number": 2}),
            PDFPageInput.model_validate(common | {"document_id": "other"}),
        ]
        sources = [await registry.resolve(page) for page in inputs]
        assert len({source.name for source in sources}) == 4
        assert all(len(source.name) <= 256 for source in sources)
        for page, source in zip(inputs, sources, strict=True):
            assert await registry.read(source) == page
            evidence = registry.project(source, TEXT_EVIDENCE_PROJECTION_KEY)
            assert isinstance(evidence, dict)
            assert evidence["content"] == f"{page.document_id}\n{page.text}"
            assert evidence["metadata"] == {
                "document_id": page.document_id,
                "document_sha256": page.document_sha256,
                "page_number": page.page_number,
            }

    asyncio.run(scenario())


class _EvidencePipeline:
    async def extract(self, request, /):
        return tuple(
            MemoryEntryInput(
                kind=kind,
                text=source.projection(TEXT_EVIDENCE_PROJECTION_KEY)["content"] + suffix,
                sources=(source,),
            )
            for source in request.sources
            for kind, suffix in (("page", ""), ("duplicate-page", "\nAdditional passage"))
        )


def test_native_retrieval_is_nonempty_distinct_scoped_and_preserves_old_citations(tmp_path: Path) -> None:
    async def scenario() -> None:
        config = BuiltinConfig(database=SQLiteConfig(url=f"sqlite+aiosqlite:///{tmp_path / 'pdf.db'}"))
        registry = SourceDefinitionRegistry((PDF_PAGE_SOURCE_DEFINITION,))
        writer = _writer([
            "Consolidated Statement of Income\nNet revenue 1200\nOperating income 400",
            "Statement of Cash Flows\nDepreciation and amortization 80\nCapital expenditures 120",
            "Legal Proceedings\nLitigation contingencies involving suppliers",
        ])
        raw = _bytes(writer)
        pages = parse_pdf_document(PDFDocumentInput(document_id="ACME_2024", content=raw))
        observations = [project_source_for_transport(registry, await registry.resolve(page)) for page in pages]
        async with open_builtin_runtime(config, candidate_pipeline=_EvidencePipeline()) as runtime:
            assert runtime.scopes is not None
            scope = await runtime.scopes.create(ScopeDraft(title="Reports", summary="Reports", idempotency_key="pdf"))
            other = await runtime.scopes.create(ScopeDraft(title="Other", summary="Other", idempotency_key="other"))
            await runtime.ingestion.register(manifest_for_definition(PDF_PAGE_SOURCE_DEFINITION))
            for observation in observations:
                await runtime.ingestion.submit(
                    SubmitSourceObservation(scope_id=scope.scope_id, observation=observation)
                )
            unrelated = project_source_for_transport(
                registry,
                await registry.resolve(
                    PDFPageInput(
                        document_id="PRIVATE_OTHER",
                        document_sha256="b" * 64,
                        page_number=1,
                        text="ACME depreciation capital expenditures " * 20,
                    )
                ),
            )
            await runtime.ingestion.submit(SubmitSourceObservation(scope_id=other.scope_id, observation=unrelated))
            for scope_id in (scope.scope_id, other.scope_id):
                memory = runtime.memory.for_scope(scope_id)
                while (await memory.flush()).processed:
                    pass
        async with open_builtin_runtime(config, candidate_pipeline=_EvidencePipeline()) as runtime:
            memory = runtime.memory.for_scope(scope.scope_id)
            query = "What were ACME FY2024 depreciation and capital expenditures?"
            first = await search_pdf_pages(memory, query, limit=1)
            assert len(first) == 1
            cited = (await memory.get(GetMemoryEntryRequest(citation=first[0]))).entry
            assert [reference.source_id for reference in cited.sources] == [observations[1].name]
            await memory.remember(
                RememberMemoryRequest(
                    entries=(
                        MemoryEntryInput(
                            kind="unrelated",
                            text="ACME depreciation capital expenditures note without PDF evidence",
                        ),
                    )
                )
            )
            writer.add_metadata({"/Title": "Revised report"})
            updated = parse_pdf_document(PDFDocumentInput(document_id="ACME_2024", content=_bytes(writer)))
            updated_source = project_source_for_transport(registry, await registry.resolve(updated[1]))
            assert updated_source.name != observations[1].name
            await runtime.ingestion.submit(SubmitSourceObservation(scope_id=scope.scope_id, observation=updated_source))
            while (await memory.flush()).processed:
                pass
            citations = await search_pdf_pages(memory, query, limit=10)
            page_ids = []
            for citation in citations:
                entry = (await memory.get(GetMemoryEntryRequest(citation=citation))).entry
                page_ids.extend(reference.source_id for reference in entry.sources)
            assert citations
            assert len(page_ids) == len(set(page_ids))
            assert unrelated.name not in page_ids
            assert updated_source.name in page_ids and observations[1].name in page_ids
            assert (await memory.get(GetMemoryEntryRequest(citation=first[0]))).entry == cited
            assert await search_pdf_pages(memory, "nonexistentzzzz", limit=5) == ()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "question",
    [
        "What is Northstar Finance's net revenue for FY2024?",
        "What is NF's net revenue for FY2024?",
        "Does Northstar Finance have an improving operating margin profile as of FY2024?",
    ],
)
def test_report_owner_beats_other_companies_repeating_the_question(tmp_path: Path, question: str) -> None:
    async def scenario() -> None:
        config = BuiltinConfig(database=SQLiteConfig(url=f"sqlite+aiosqlite:///{tmp_path / 'owners.db'}"))
        registry = SourceDefinitionRegistry((PDF_PAGE_SOURCE_DEFINITION,))
        documents = (
            (
                "NORTHSTAR_FINANCE_2024",
                "Northstar Finance (NF)\nConsolidated Statements of Operations\nNet revenue 90\nOperating income 30",
            ),
            ("OTHER_2024", "Northstar Finance net revenue in 2024 analysis. " * 20),
        )
        observations = [
            project_source_for_transport(
                registry,
                await registry.resolve(
                    parse_pdf_document(PDFDocumentInput(document_id=name, content=_bytes(_writer([body]))))[0]
                ),
            )
            for name, body in documents
        ]
        async with open_builtin_runtime(config, candidate_pipeline=_EvidencePipeline()) as runtime:
            assert runtime.scopes is not None
            scope = await runtime.scopes.create(ScopeDraft(title="Owners", summary="Reports", idempotency_key="owners"))
            await runtime.ingestion.register(manifest_for_definition(PDF_PAGE_SOURCE_DEFINITION))
            for observation in observations:
                await runtime.ingestion.submit(
                    SubmitSourceObservation(scope_id=scope.scope_id, observation=observation)
                )
            memory = runtime.memory.for_scope(scope.scope_id)
            while (await memory.flush()).processed:
                pass
        async with open_builtin_runtime(config) as runtime:
            memory = runtime.memory.for_scope(scope.scope_id)
            citations = await search_pdf_pages(memory, question, limit=1)
            assert len(citations) == 1
            entry = (await memory.get(GetMemoryEntryRequest(citation=citations[0]))).entry
            assert tuple(reference.source_id for reference in entry.sources) == (observations[0].name,)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("question", "documents", "expected_document", "expected_page", "limit"),
    [
        (
            "Who are the primary customers of Northstar Finance?",
            [
                (
                    "NORTHSTAR_FINANCE_2024",
                    [
                        "Consolidated Statements of Income\nNet revenues 1200\nOperating income 300",
                        "Our Customers\nOur primary customers are independent retailers and local businesses.",
                    ],
                ),
            ],
            "NORTHSTAR_FINANCE_2024",
            2,
            1,
        ),
        (
            "What is Northstar Finance's net income for FY2024?",
            [
                ("NORTHSTAR_FINANCE_2023", ["Consolidated Statements of Income\n" + "Net income 300\n" * 30]),
                ("NORTHSTAR_FINANCE_2024", ["Consolidated Statements of Income\nNet income 300"]),
            ],
            "NORTHSTAR_FINANCE_2024",
            1,
            1,
        ),
        (
            "What is NnN's net income for FY2024?",
            [
                ("NORTHSTAR_NUTRITION_2023", ["Consolidated Statements of Income\n" + "Net income 300\n" * 30]),
                ("NORTHSTAR_NUTRITION_2024", ["Consolidated Statements of Income\nNet income 300"]),
                ("OTHER_2024", ["Consolidated Statements of Income\n" + "Net income 300\n" * 30]),
            ],
            "NORTHSTAR_NUTRITION_2024",
            1,
            1,
        ),
        (
            "Does Northstar Finance maintain a stable trend of dividend distribution?",
            [
                ("NORTHSTAR_FINANCE_2023", ["Stable dividend distribution Northstar Finance\n" * 10] * 25),
                ("NORTHSTAR_FINANCE_2024", ["Cash dividends declared and paid 100"]),
            ],
            "NORTHSTAR_FINANCE_2024",
            1,
            2,
        ),
    ],
)
def test_query_intent_and_report_period_are_preserved(
    tmp_path: Path,
    question: str,
    documents: list[tuple[str, list[str]]],
    expected_document: str,
    expected_page: int,
    limit: int,
) -> None:
    async def scenario() -> None:
        config = BuiltinConfig(database=SQLiteConfig(url=f"sqlite+aiosqlite:///{tmp_path / 'intent.db'}"))
        registry = SourceDefinitionRegistry((PDF_PAGE_SOURCE_DEFINITION,))
        observations = []
        expected_source = ""
        for name, texts in documents:
            for page in parse_pdf_document(PDFDocumentInput(document_id=name, content=_bytes(_writer(texts)))):
                observation = project_source_for_transport(registry, await registry.resolve(page))
                observations.append(observation)
                if name == expected_document and page.page_number == expected_page:
                    expected_source = observation.name
        async with open_builtin_runtime(config, candidate_pipeline=_EvidencePipeline()) as runtime:
            assert runtime.scopes is not None
            scope = await runtime.scopes.create(
                ScopeDraft(title="Reports", summary="Reports", idempotency_key="intent")
            )
            await runtime.ingestion.register(manifest_for_definition(PDF_PAGE_SOURCE_DEFINITION))
            for observation in observations:
                await runtime.ingestion.submit(
                    SubmitSourceObservation(scope_id=scope.scope_id, observation=observation)
                )
            memory = runtime.memory.for_scope(scope.scope_id)
            while (await memory.flush()).processed:
                pass
        async with open_builtin_runtime(config) as runtime:
            memory = runtime.memory.for_scope(scope.scope_id)
            citations = await search_pdf_pages(memory, question, limit=limit)
            assert len(citations) == limit
            entries = [(await memory.get(GetMemoryEntryRequest(citation=citation))).entry for citation in citations]
            assert all(len(entry.sources) == 1 for entry in entries)
            assert expected_source in {entry.sources[0].source_id for entry in entries}

    asyncio.run(scenario())


class _FullPagePipeline:
    def __init__(self, suffix: str) -> None:
        self.suffix = suffix

    async def extract(self, request, /):
        return tuple(
            MemoryEntryInput(
                kind="page",
                text=source.projection(TEXT_EVIDENCE_PROJECTION_KEY)["content"] + self.suffix,
                sources=(source,),
            )
            for source in request.sources
        )


@pytest.mark.parametrize("suffix", ["", " altered"])
def test_full_page_larger_than_memory_summary_limit_survives_restart(tmp_path: Path, suffix: str) -> None:
    async def scenario() -> None:
        config = BuiltinConfig(database=SQLiteConfig(url=f"sqlite+aiosqlite:///{tmp_path / 'large.db'}"))
        registry = SourceDefinitionRegistry((PDF_PAGE_SOURCE_DEFINITION,))
        body = "Consolidated Income Statement\n" + "Revenue assets operating income 12345.\n" * 260
        page = parse_pdf_document(PDFDocumentInput(document_id="NORTHSTAR_2024", content=_bytes(_writer([body]))))[0]
        source = project_source_for_transport(registry, await registry.resolve(page))
        projection = source.projection(TEXT_EVIDENCE_PROJECTION_KEY)
        assert isinstance(projection, dict)
        text = projection["content"]
        assert isinstance(text, str)
        assert len(text.encode("utf-8")) > 8192
        async with open_builtin_runtime(config, candidate_pipeline=_FullPagePipeline(suffix)) as runtime:
            assert runtime.scopes is not None
            scope = await runtime.scopes.create(
                ScopeDraft(title="Large PDF", summary="Report", idempotency_key="large")
            )
            await runtime.ingestion.register(manifest_for_definition(PDF_PAGE_SOURCE_DEFINITION))
            await runtime.ingestion.submit(SubmitSourceObservation(scope_id=scope.scope_id, observation=source))
            memory = runtime.memory.for_scope(scope.scope_id)
            if suffix:
                with pytest.raises(InvalidMemoryCandidateError):
                    await memory.flush()
                return
            while (await memory.flush()).processed:
                pass
            with pytest.raises(InvalidMemoryCandidateError):
                await memory.remember(RememberMemoryRequest(entries=(MemoryEntryInput(kind="summary", text=body),)))
        async with open_builtin_runtime(config) as runtime:
            memory = runtime.memory.for_scope(scope.scope_id)
            citations = await search_pdf_pages(memory, "Northstar FY2024 operating income", limit=1)
            assert len(citations) == 1
            entry = (await memory.get(GetMemoryEntryRequest(citation=citations[0]))).entry
            assert entry.text == text.strip()
            assert [reference.source_id for reference in entry.sources] == [source.name]

    asyncio.run(scenario())


class _UntouchedMemory:
    async def search(self, _request: object, /) -> Never:
        raise AssertionError("Invalid limits must fail before Memory search")  # noqa: TRY003

    async def get(self, _request: object, /) -> Never:
        raise AssertionError("Invalid limits must fail before Memory read")  # noqa: TRY003


@pytest.mark.parametrize("limit", [0, -1, True, 1.5])
def test_invalid_search_limit_fails_before_touching_memory(limit) -> None:
    async def scenario() -> None:
        with pytest.raises(ValueError):
            await search_pdf_pages(_UntouchedMemory(), "revenue", limit=limit)

    asyncio.run(scenario())
