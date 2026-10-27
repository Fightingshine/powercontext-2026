"""RecallCoach FastAPI application."""

from __future__ import annotations

import threading
from datetime import date, timedelta
from typing import Any, Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import coach
from .config import DATA_DIR, ROOT, SAMPLES_DIR, SEEKDB_DIR
from .embedder import embedder_status
from .evidence import log, recent
from .ingest import chunk_text, extract_text, load_sample_files
from .memory import MemoryClient, PowerContextError, parse_prepared
from .seekdb_store import StudyStore

app = FastAPI(title="RecallCoach · 期末复习教练", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(ROOT / "app/static")), name="static")

_LOCK = threading.Lock()
_STORE: StudyStore | None = None
_MEMORY: MemoryClient | None = None


def get_store() -> StudyStore:
    global _STORE
    with _LOCK:
        if _STORE is None:
            _STORE = StudyStore(db_path=SEEKDB_DIR)
        return _STORE


def get_memory() -> MemoryClient:
    global _MEMORY
    with _LOCK:
        if _MEMORY is None:
            _MEMORY = MemoryClient()
        return _MEMORY


class TextMaterial(BaseModel):
    course: str = Field(min_length=1, max_length=80)
    chapter: str | None = Field(default=None, max_length=120)
    text: str = Field(min_length=10)
    source: str | None = Field(default=None, max_length=200)


class AskRequest(BaseModel):
    learner: str = Field(default="guest", max_length=60)
    query: str = Field(min_length=1, max_length=500)
    course: str | None = None


class QuizRequest(BaseModel):
    learner: str = Field(default="guest", max_length=60)
    course: str | None = None
    count: int = Field(default=5, ge=1, le=10)


class GradeRequest(BaseModel):
    learner: str = Field(default="guest", max_length=60)
    course: str = Field(min_length=1)
    chapter: str = Field(min_length=1)
    term: str = Field(min_length=1, max_length=80)
    rating: Literal["mastered", "fuzzy", "forgot"]
    question_type: str = "fill"


class SummaryRequest(BaseModel):
    learner: str = Field(default="guest", max_length=60)
    course: str = Field(default="综合")
    total: int = Field(default=0, ge=0, le=100)
    mastered: int = Field(default=0, ge=0, le=100)
    fuzzy: int = Field(default=0, ge=0, le=100)
    forgot: int = Field(default=0, ge=0, le=100)


class PlanRequest(BaseModel):
    learner: str = Field(default="guest", max_length=60)
    days: int | None = Field(default=None, ge=1, le=30)
    minutes: int | None = Field(default=None, ge=15, le=240)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(ROOT / "app/templates/index.html")


@app.get("/api/status")
def status() -> dict[str, Any]:
    store = get_store()
    stats = store.stats()
    memory_ok = get_memory().health()
    return {
        "ok": True,
        "embedder": embedder_status(),
        "seekdb": {
            "path": str(SEEKDB_DIR),
            "chunks": stats["total_chunks"],
            "collection": "study_chunks",
            "index": "HNSW cosine + IK fulltext",
        },
        "powercontext": {"url": get_memory().base_url, "ready": memory_ok},
        "data_dir": str(DATA_DIR),
        "today": date.today().isoformat(),
    }


@app.post("/api/seed")
def seed() -> dict[str, Any]:
    store = get_store()
    total = 0
    imported = []
    for material in load_sample_files(SAMPLES_DIR):
        count = store.upsert_documents(
            course=str(material["course"]),
            source=str(material["source"]),
            chunks=material["chunks"],  # type: ignore[arg-type]
        )
        total += count
        imported.append({"course": material["course"], "source": material["source"], "chunks": count})
    log("app", f"载入示例资料：{total} 个知识块", {"materials": imported})
    return {"ok": True, "imported": imported, "total_chunks": total, "stats": store.stats()}


@app.post("/api/materials/text")
def add_text_material(payload: TextMaterial) -> dict[str, Any]:
    store = get_store()
    chunks = chunk_text(payload.text)
    if payload.chapter:
        for chunk in chunks:
            if chunk["chapter"] == "全文":
                chunk["chapter"] = payload.chapter
    source = payload.source or f"{payload.course}-粘贴内容"
    count = store.upsert_documents(payload.course, source, chunks)
    return {"ok": True, "chunks": count, "stats": store.stats()}


@app.post("/api/materials/file")
async def add_file_material(
    file: UploadFile = File(...),
    course: str = Form(...),
    chapter: str = Form(""),
) -> dict[str, Any]:
    store = get_store()
    data = await file.read()
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="文件超过 8 MB，请拆分后再导入")
    try:
        text = extract_text(file.filename or "material.txt", data)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not text.strip():
        raise HTTPException(status_code=400, detail="文件里没有可读取的文字")
    chunks = chunk_text(text)
    if chapter:
        for chunk in chunks:
            if chunk["chapter"] == "全文":
                chunk["chapter"] = chapter
    count = store.upsert_documents(course, file.filename or "upload", chunks)
    return {"ok": True, "chunks": count, "stats": store.stats()}


@app.get("/api/materials")
def materials() -> dict[str, Any]:
    return {"ok": True, "stats": get_store().stats()}


@app.post("/api/ask")
def ask(payload: AskRequest) -> dict[str, Any]:
    store = get_store()
    memory = get_memory()
    try:
        context = memory.prepare(payload.learner, payload.query, max_bytes=5000)
    except PowerContextError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    retrieval = store.hybrid_search(payload.query, payload.course)
    answer = coach.extractive_answer(payload.query, retrieval["hits"])
    if not retrieval["hits"]:
        try:
            memory.remember(
                payload.learner,
                "unresolved",
                f"待解决｜{payload.query[:120]}",
                reason="检索无结果，值得补充资料",
            )
        except PowerContextError:
            pass
    return {
        "ok": True,
        "answer": answer["answer"],
        "citations": answer["citations"],
        "retrieval": {
            "mode": retrieval["mode"],
            "hits": len(retrieval["hits"]),
            "distances": [hit["distance"] for hit in retrieval["hits"][:5]],
        },
        "memory": {
            "status": context.get("status"),
            "scope_hit": bool(context.get("content")),
            "content": context.get("content") or "",
            "items": parse_prepared(context.get("content") or ""),
        },
    }


@app.post("/api/quiz")
def quiz(payload: QuizRequest) -> dict[str, Any]:
    store = get_store()
    memory = get_memory()
    try:
        records = memory.list_memories(payload.learner)
    except PowerContextError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    parsed = coach.parse_memories(records)
    chunks = store.all_chunks(payload.course)
    questions = coach.make_quiz(
        chunks, count=payload.count, weak_topics=parsed["weak_topics"]
    )
    return {
        "ok": True,
        "questions": questions,
        "memory_used": {
            "weak_topics": [
                {"course": item["course"], "chapter": item["chapter"], "detail": item["detail"]}
                for item in parsed["weak"]
            ],
            "count": len(parsed["weak"]),
        },
        "knowledge": {"chunks": len(chunks), "course": payload.course or "全部"},
    }


@app.post("/api/quiz/grade")
def grade(payload: GradeRequest) -> dict[str, Any]:
    memory = get_memory()
    if payload.rating == "mastered":
        text = coach.format_mastered(payload.course, payload.chapter, payload.term)
        kind = "mastered"
        advice = "已掌握，2 天后再快速回顾一次即可。"
        next_days = 2
    else:
        label = "模糊" if payload.rating == "fuzzy" else "不会"
        text = coach.format_weak(payload.course, payload.chapter, payload.term, label)
        kind = "weak_point"
        advice = "已标记为薄弱点，明天的复习计划会优先安排。" if payload.rating == "forgot" else "先回看笔记，1 天后再自测一次。"
        next_days = 1
    try:
        memory.remember(payload.learner, kind, text, reason=f"自测自评：{payload.rating}")
    except PowerContextError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "ok": True,
        "saved": text,
        "kind": kind,
        "next_review": (date.today() + timedelta(days=next_days)).isoformat(),
        "advice": advice,
    }


@app.post("/api/session/summary")
def session_summary(payload: SummaryRequest) -> dict[str, Any]:
    memory = get_memory()
    if payload.total <= 0:
        return {"ok": True, "saved": False}
    text = coach.format_progress(
        payload.course, payload.mastered, payload.fuzzy, payload.forgot, payload.total
    )
    try:
        memory.remember(payload.learner, "progress", text, reason="自测会话小结")
    except PowerContextError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"ok": True, "saved": True, "text": text}


@app.post("/api/plan")
def plan(payload: PlanRequest) -> dict[str, Any]:
    store = get_store()
    memory = get_memory()
    try:
        records = memory.list_memories(payload.learner)
        parsed = coach.parse_memories(records)
        context = memory.prepare(
            payload.learner,
            f"复习计划 薄弱点 偏好 {coach.weak_hint(parsed)}".strip(),
            max_bytes=6000,
        )
    except PowerContextError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    days = payload.days or parsed["preferences"].get("days") or 7
    minutes = payload.minutes or parsed["preferences"].get("minutes") or 60
    stats = store.stats()
    result = coach.build_plan(stats["courses"], parsed, days, minutes)
    try:
        memory.remember(
            payload.learner,
            "preference",
            coach.format_preference(minutes, days),
            reason="复习计划偏好",
        )
        preview = "、".join(
            f"{item['course']}·{item['chapter']}" for item in result["priorities"][:4]
        )
        memory.remember(
            payload.learner,
            "plan",
            f"计划｜{date.today().isoformat()}｜{days}天｜每日{minutes}分钟｜优先：{preview}",
            reason="生成复习计划",
        )
    except PowerContextError:
        pass
    return {
        "ok": True,
        "plan": result,
        "inputs": {"days": days, "minutes": minutes, "from_memory": payload.days is None or payload.minutes is None},
        "memory_used": {
            "weak": parsed["weak"],
            "mastered": parsed["mastered"],
            "preferences": parsed["preferences"],
            "weak_topics": len(parsed["weak"]),
        },
        "memory_evidence": {
            "status": context.get("status"),
            "content": context.get("content") or "",
            "items": parse_prepared(context.get("content") or ""),
        },
    }


@app.get("/api/memory/{learner}")
def memory_view(learner: str) -> dict[str, Any]:
    memory = get_memory()
    try:
        records = memory.list_memories(learner)
        scope_id = memory.scope_id(learner)
    except PowerContextError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    parsed = coach.parse_memories(records)
    items = []
    for record in records:
        artifact = record.get("artifact") or {}
        items.append(
            {
                "kind": record.get("kind"),
                "text": record.get("text"),
                "state": record.get("state"),
                "id": artifact.get("artifact_id") or artifact.get("id"),
            }
        )
    return {
        "ok": True,
        "scope_id": scope_id,
        "count": len(items),
        "items": items,
        "weak": parsed["weak"],
        "mastered": parsed["mastered"],
        "preferences": parsed["preferences"],
    }


@app.get("/api/evidence")
def evidence() -> dict[str, Any]:
    return {"ok": True, "events": recent(40)}


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "powercontext": get_memory().health(),
        "seekdb_dir": str(SEEKDB_DIR),
    }
