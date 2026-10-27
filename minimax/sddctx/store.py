"""seekdb 资料索引：规格、代码、测试的统一存储与混合检索。

使用方式：``pylibseekdb``（seekdb 的 Python 绑定）直接执行 SQL，
因此每一条检索都是一条可被评审用任意 SQL 客户端复现的真实语句。

表 ``sdd_materials`` 同时建了全文索引（IK 分词）与向量索引（HNSW），
检索时用 RRF 把两路结果合并：

* 全文路：``MATCH(content) AGAINST('<query>')``
* 向量路：``ORDER BY l2_distance(embedding, '<vector>') APPROXIMATE``
"""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path
from typing import Any, Iterable, Sequence

from . import config
from .embedder import get_embedder, to_sql_vector

_LOCK = threading.RLock()

_COLUMNS = (
    "id, project, kind, rel_path, symbol, spec_id, related_symbols, related_tests, "
    "start_line, end_line, content_hash, content"
)


def sql_literal(value: Any) -> str:
    """把 Python 值渲染成安全的 SQL 字面量。"""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    text = text.replace("\\", "\\\\").replace("'", "''")
    return "'" + text + "'"


def sql_list(values: Sequence[str]) -> str:
    """渲染 ``IN (...)`` 列表。"""
    return "(" + ", ".join(sql_literal(value) for value in values) + ")"


def content_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


class SeekdbUnavailable(RuntimeError):
    """运行环境缺少 seekdb 依赖时抛出。"""


class MaterialStore:
    """工程资料索引。"""

    def __init__(self, db_dir: Path | None = None) -> None:
        try:
            import pylibseekdb as seekdb
        except ImportError as exc:  # pragma: no cover - 依赖缺失路径
            raise SeekdbUnavailable(
                "缺少 seekdb 依赖，请先执行：pip install pylibseekdb==1.4.0.post1"
            ) from exc

        self.db_dir = Path(db_dir or config.SEEKDB_DIR)
        self.db_dir.mkdir(parents=True, exist_ok=True)
        self._seekdb = seekdb
        self._instance = seekdb.open(db_dir=str(self.db_dir))
        self._conn = self._instance.connect(database="test", autocommit=True)
        self._cursor = self._conn.cursor()
        self.embedder = get_embedder()
        self.statements: list[str] = []
        self._ensure_database()
        self.ensure_schema()

    def _ensure_database(self) -> None:
        """创建专用数据库 ``sddctx``（嵌入式运行时默认只有 ``test``）。"""
        self._execute("CREATE DATABASE IF NOT EXISTS sddctx")
        self._cursor.close()
        self._conn.close()
        self._conn = self._instance.connect(database="sddctx", autocommit=True)
        self._cursor = self._conn.cursor()

    # ------------------------------------------------------------------ schema
    def ensure_schema(self) -> None:
        """建表并建立全文索引与向量索引。"""
        ddl = f"""
        CREATE TABLE IF NOT EXISTS sdd_materials (
          id INT PRIMARY KEY AUTO_INCREMENT,
          project VARCHAR(64) NOT NULL,
          kind VARCHAR(16) NOT NULL,
          rel_path VARCHAR(512) NOT NULL,
          symbol VARCHAR(160) NOT NULL DEFAULT '',
          spec_id VARCHAR(64) NOT NULL DEFAULT '',
          related_symbols VARCHAR(1024) NOT NULL DEFAULT '',
          related_tests VARCHAR(1024) NOT NULL DEFAULT '',
          start_line INT NOT NULL DEFAULT 0,
          end_line INT NOT NULL DEFAULT 0,
          content_hash VARCHAR(64) NOT NULL DEFAULT '',
          content TEXT NOT NULL,
          embedding VECTOR({config.EMBED_DIM}),
          FULLTEXT INDEX idx_sdd_fts (content) WITH PARSER ik,
          VECTOR INDEX idx_sdd_vec (embedding) WITH (DISTANCE=cosine, TYPE=hnsw, LIB=vsag)
        ) ORGANIZATION = HEAP
        """
        self._execute(ddl)

    def _execute(self, sql: str) -> list[tuple]:
        """执行一条 SQL，记录语句并返回结果行。"""
        with _LOCK:
            self.statements.append(sql)
            self._cursor.execute(sql)
            try:
                return list(self._cursor.fetchall())
            except Exception:  # pragma: no cover - 无结果集的语句
                return []

    # ------------------------------------------------------------------ writes
    def replace_project(self, project: str, chunks: Iterable[dict[str, Any]]) -> int:
        """用给定资料整体替换某个项目的索引内容。

        采用"先删后插"而不是增量更新，这样规格或代码一旦变化，
        索引里不会残留旧内容——这是赛题"重新导入后应使用更新内容"的基础。
        """
        chunks = list(chunks)
        with _LOCK:
            self._execute(f"DELETE FROM sdd_materials WHERE project = {sql_literal(project)}")
            for chunk in chunks:
                embedding = to_sql_vector(self.embedder.embed_one(chunk["content"]))
                self._execute(
                    "INSERT INTO sdd_materials "
                    "(project, kind, rel_path, symbol, spec_id, related_symbols, related_tests, "
                    "start_line, end_line, content_hash, content, embedding) VALUES ("
                    + ", ".join(
                        sql_literal(chunk.get(key))
                        for key in (
                            "project",
                            "kind",
                            "rel_path",
                            "symbol",
                            "spec_id",
                            "related_symbols",
                            "related_tests",
                        )
                    )
                    + ", "
                    + ", ".join(str(int(chunk.get(key) or 0)) for key in ("start_line", "end_line"))
                    + ", "
                    + sql_literal(content_hash(chunk["content"]))
                    + ", "
                    + sql_literal(chunk["content"])
                    + ", "
                    + sql_literal(embedding)
                    + ")"
                )
        return len(chunks)

    # ------------------------------------------------------------------- reads
    @staticmethod
    def _row_to_hit(row: tuple) -> dict[str, Any]:
        return {
            "id": row[0],
            "project": row[1],
            "kind": row[2],
            "path": row[3],
            "symbol": row[4],
            "spec_id": row[5],
            "related_symbols": [item for item in (row[6] or "").split(",") if item],
            "related_tests": [item for item in (row[7] or "").split(",") if item],
            "start_line": row[8],
            "end_line": row[9],
            "content_hash": row[10],
            "content": row[11],
        }

    def search(
        self, project: str, kind: str, query: str, top_k: int = 8
    ) -> list[dict[str, Any]]:
        """混合检索：全文（IK）+ 向量（HNSW）两路结果按 RRF 合并。"""
        ranked: dict[int, dict[str, Any]] = {}

        fulltext_sql = (
            f"SELECT {_COLUMNS}, MATCH(content) AGAINST({sql_literal(query)}) AS ft_score "
            f"FROM sdd_materials WHERE project = {sql_literal(project)} AND kind = {sql_literal(kind)} "
            f"AND MATCH(content) AGAINST({sql_literal(query)}) ORDER BY ft_score DESC LIMIT {int(top_k)}"
        )
        try:
            rows = self._execute(fulltext_sql)
        except Exception:
            rows = []
        for position, row in enumerate(rows):
            hit = self._row_to_hit(row)
            hit["fulltext_rank"] = position + 1
            hit["fulltext_score"] = row[12]
            ranked[hit["id"]] = hit

        vector = to_sql_vector(self.embedder.embed_one(query))
        vector_sql = (
            f"SELECT {_COLUMNS}, l2_distance(embedding, {sql_literal(vector)}) AS vec_dist "
            f"FROM sdd_materials WHERE project = {sql_literal(project)} AND kind = {sql_literal(kind)} "
            f"ORDER BY vec_dist APPROXIMATE LIMIT {int(top_k)}"
        )
        try:
            rows = self._execute(vector_sql)
        except Exception:
            rows = []
        for position, row in enumerate(rows):
            hit = self._row_to_hit(row)
            hit["vector_rank"] = position + 1
            hit["vector_distance"] = row[12]
            merged = ranked.setdefault(hit["id"], hit)
            merged["vector_rank"] = hit["vector_rank"]
            merged["vector_distance"] = hit["vector_distance"]
            merged.setdefault("fulltext_rank", None)
            merged.setdefault("fulltext_score", None)

        def rrf(hit: dict[str, Any]) -> float:
            score = 0.0
            if hit.get("fulltext_rank"):
                score += 1.0 / (60 + hit["fulltext_rank"])
            if hit.get("vector_rank"):
                score += 1.0 / (60 + hit["vector_rank"])
            return score

        hits = list(ranked.values())
        for hit in hits:
            hit["rrf_score"] = round(rrf(hit), 6)
        hits.sort(key=lambda item: (-item["rrf_score"], item["id"]))
        return hits[:top_k]

    def fetch_by_symbols(self, project: str, kind: str, symbols: Sequence[str]) -> list[dict[str, Any]]:
        """按符号精确取回资料条目。"""
        if not symbols:
            return []
        sql = (
            f"SELECT {_COLUMNS} FROM sdd_materials WHERE project = {sql_literal(project)} "
            f"AND kind = {sql_literal(kind)} AND symbol IN {sql_list(sorted(set(symbols)))} ORDER BY id"
        )
        return [self._row_to_hit(row) for row in self._execute(sql)]

    def fetch_by_paths(self, project: str, kind: str, paths: Sequence[str]) -> list[dict[str, Any]]:
        """按文件路径精确取回资料条目。"""
        if not paths:
            return []
        sql = (
            f"SELECT {_COLUMNS} FROM sdd_materials WHERE project = {sql_literal(project)} "
            f"AND kind = {sql_literal(kind)} AND rel_path IN {sql_list(sorted(set(paths)))} ORDER BY id"
        )
        return [self._row_to_hit(row) for row in self._execute(sql)]

    def fetch_by_spec_ids(self, project: str, spec_ids: Sequence[str]) -> list[dict[str, Any]]:
        """按规格编号精确取回规格条目。"""
        if not spec_ids:
            return []
        sql = (
            f"SELECT {_COLUMNS} FROM sdd_materials WHERE project = {sql_literal(project)} "
            f"AND kind = 'spec' AND spec_id IN {sql_list(sorted(set(spec_ids)))} ORDER BY id"
        )
        return [self._row_to_hit(row) for row in self._execute(sql)]

    def fetch_by_path_pattern(self, project: str, kind: str, pattern: str) -> list[dict[str, Any]]:
        """按文件路径通配符取回条目（例如 ``%test_repository_%``）。"""
        sql = (
            f"SELECT {_COLUMNS} FROM sdd_materials WHERE project = {sql_literal(project)} "
            f"AND kind = {sql_literal(kind)} AND rel_path LIKE {sql_literal(pattern)} ORDER BY id"
        )
        return [self._row_to_hit(row) for row in self._execute(sql)]

    def fetch_specs_by_symbol(self, project: str, symbols: Sequence[str]) -> list[dict[str, Any]]:
        """取回所有约束了给定符号的规格条目。

        取项目全部规格后在 Python 侧按 ``related_symbols`` 求交集，
        避免用 ``LIKE`` 匹配符号名时把下划线当成通配符。
        """
        wanted = set(symbols)
        if not wanted:
            return []
        sql = (
            f"SELECT {_COLUMNS} FROM sdd_materials WHERE project = {sql_literal(project)} "
            f"AND kind = 'spec' ORDER BY id"
        )
        hits = [self._row_to_hit(row) for row in self._execute(sql)]
        return [hit for hit in hits if wanted & set(hit["related_symbols"])]

    def stats(self) -> dict[str, Any]:
        """索引概览。"""
        rows = self._execute(
            "SELECT project, kind, COUNT(*) FROM sdd_materials GROUP BY project, kind ORDER BY project, kind"
        )
        summary: dict[str, dict[str, int]] = {}
        for project, kind, count in rows:
            summary.setdefault(project, {})[kind] = count
        return {"by_project": summary, "statements": len(self.statements)}

    def close(self) -> None:
        try:
            self._cursor.close()
            self._conn.close()
            self._instance.close()
        except Exception:  # pragma: no cover - 关闭路径容错
            pass

    def __enter__(self) -> "MaterialStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
