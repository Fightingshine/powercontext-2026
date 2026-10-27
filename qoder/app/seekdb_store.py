"""seekdb-backed knowledge store: vector + IK full-text hybrid retrieval."""

from __future__ import annotations

import hashlib
import threading
from typing import Any

from .config import COLLECTION_NAME, EMBED_DIM, SEEKDB_DIR
from .evidence import log

_LOCK = threading.RLock()


class StudyStore:
    def __init__(self, db_path=SEEKDB_DIR, embedder=None) -> None:
        import pyseekdb
        from pyseekdb import (
            FulltextIndexConfig,
            HNSWConfiguration,
            Schema,
            VectorIndexConfig,
        )

        from .embedder import get_embedder

        self.db_path = db_path
        self.db_path.mkdir(parents=True, exist_ok=True)
        self.embedder = embedder or get_embedder()
        self._pyseekdb = pyseekdb
        self.client = pyseekdb.Client(path=str(self.db_path), database="test")
        self.schema = Schema(
            vector_index=VectorIndexConfig(
                hnsw=HNSWConfiguration(dimension=EMBED_DIM, distance="cosine"),
                embedding_function=None,
            ),
            fulltext_index=FulltextIndexConfig(analyzer="ik"),
        )
        self.collection = self.client.get_or_create_collection(
            name=COLLECTION_NAME, schema=self.schema
        )
        log(
            "seekdb",
            "打开 seekdb 集合（HNSW cosine + IK 全文索引）",
            {"path": str(self.db_path), "collection": COLLECTION_NAME},
        )

    # ------------------------------------------------------------------ writes
    def upsert_documents(
        self, course: str, source: str, chunks: list[dict[str, str]]
    ) -> int:
        if not chunks:
            return 0
        source_key = hashlib.sha1(source.encode("utf-8")).hexdigest()[:12]
        ids = [f"{source_key}:{chunk.get('index', i)}" for i, chunk in enumerate(chunks)]
        metadatas = [
            {
                "course": course,
                "chapter": chunk.get("chapter") or "全文",
                "source": source,
                "chunk_index": int(chunk.get("index", i)),
            }
            for i, chunk in enumerate(chunks)
        ]
        documents = [chunk["text"] for chunk in chunks]
        vectors = self.embedder.embed(documents)
        with _LOCK:
            for start in range(0, len(ids), 32):
                self.collection.upsert(
                    ids=ids[start : start + 32],
                    embeddings=vectors[start : start + 32],
                    documents=documents[start : start + 32],
                    metadatas=metadatas[start : start + 32],
                )
        log(
            "seekdb",
            f"写入 {len(ids)} 个知识块：{course} / {source}",
            {"embedder": getattr(self.embedder, "mode", "unknown")},
        )
        return len(ids)

    # ------------------------------------------------------------------- reads
    def all_chunks(self, course: str | None = None, limit: int = 2000) -> list[dict[str, Any]]:
        where = {"course": {"$eq": course}} if course else None
        with _LOCK:
            result = self.collection.get(
                where=where,
                include=["documents", "metadatas"],
                limit=limit,
            )
        ids = result.get("ids") or []
        documents = result.get("documents") or []
        metadatas = result.get("metadatas") or []
        chunks = []
        for index, chunk_id in enumerate(ids):
            chunks.append(
                {
                    "id": chunk_id,
                    "text": documents[index] if index < len(documents) else "",
                    "metadata": metadatas[index] if index < len(metadatas) else {},
                }
            )
        return chunks

    def stats(self) -> dict[str, Any]:
        chunks = self.all_chunks(limit=5000)
        courses: dict[str, dict[str, Any]] = {}
        materials: dict[str, dict[str, Any]] = {}
        for chunk in chunks:
            meta = chunk["metadata"] or {}
            course = str(meta.get("course") or "未分类")
            chapter = str(meta.get("chapter") or "全文")
            source = str(meta.get("source") or "未命名资料")
            course_item = courses.setdefault(
                course, {"course": course, "chunks": 0, "chapters": [], "sources": []}
            )
            course_item["chunks"] += 1
            if chapter not in course_item["chapters"]:
                course_item["chapters"].append(chapter)
            if source not in course_item["sources"]:
                course_item["sources"].append(source)
            material = materials.setdefault(
                source,
                {"source": source, "course": course, "chunks": 0, "chapters": []},
            )
            material["chunks"] += 1
            if chapter not in material["chapters"]:
                material["chapters"].append(chapter)
        return {
            "total_chunks": len(chunks),
            "courses": sorted(courses.values(), key=lambda item: item["course"]),
            "materials": sorted(materials.values(), key=lambda item: item["source"]),
        }

    def hybrid_search(
        self, query: str, course: str | None = None, n_results: int = 8
    ) -> dict[str, Any]:
        vector = self.embedder.embed([query])[0]
        where = {"course": {"$eq": course}} if course else None
        query_part: dict[str, Any] = {"where_document": query}
        knn_part: dict[str, Any] = {
            "query_embeddings": [vector],
            "n_results": max(n_results * 3, 20),
        }
        if where:
            query_part["where"] = where
            knn_part["where"] = where
        with _LOCK:
            try:
                raw = self.collection.hybrid_search(
                    query=query_part,
                    knn=knn_part,
                    rank={"rrf": {"rank_window_size": 60, "rank_constant": 60}},
                    n_results=n_results,
                    include=["documents", "metadatas", "distances"],
                )
            except Exception as exc:
                log("seekdb", "混合检索失败，回退到向量检索", {"error": str(exc)})
                raw = self.collection.query(
                    query_embeddings=[vector],
                    n_results=n_results,
                    where=where,
                    include=["documents", "metadatas", "distances"],
                )
        ids = (raw.get("ids") or [[]])[0]
        documents = (raw.get("documents") or [[]])[0]
        metadatas = (raw.get("metadatas") or [[]])[0]
        distances = (raw.get("distances") or [[]])[0]
        hits = []
        for rank, chunk_id in enumerate(ids, start=1):
            hits.append(
                {
                    "rank": rank,
                    "id": chunk_id,
                    "text": documents[rank - 1] if rank - 1 < len(documents) else "",
                    "metadata": metadatas[rank - 1] if rank - 1 < len(metadatas) else {},
                    "distance": distances[rank - 1] if rank - 1 < len(distances) else None,
                }
            )
        log(
            "seekdb",
            f"混合检索：{query[:40]}（{len(hits)} 条候选）",
            {
                "course": course or "全部",
                "rrf": "rank_window_size=60, rank_constant=60",
                "top": [hit["id"] for hit in hits[:3]],
            },
        )
        return {"query": query, "course": course, "hits": hits, "mode": "hybrid-rrf"}

    # ------------------------------------------------------------------ testing
    def reset(self) -> None:
        with _LOCK:
            try:
                self.client.delete_collection(COLLECTION_NAME)
            except Exception:
                pass
            self.collection = self.client.get_or_create_collection(
                name=COLLECTION_NAME, schema=self.schema
            )
        log("seekdb", "重建知识集合（仅验证脚本使用）")
