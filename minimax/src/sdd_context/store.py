"""Real seekdb storage and lexical selection. There is no local fallback store."""

from __future__ import annotations

import os
import re
from contextlib import contextmanager
from dataclasses import dataclass, field

import pymysql

from .project import Document, Project, query_terms


@dataclass(frozen=True)
class DatabaseConfig:
    host: str = "127.0.0.1"
    port: int = 28814
    user: str = "root"
    password: str = field(default="", repr=False)
    database: str = "minimax_sdd"

    @classmethod
    def from_env(cls) -> DatabaseConfig:
        config = cls(
            host=os.environ.get("SEEKDB_HOST", "127.0.0.1"),
            port=int(os.environ.get("SEEKDB_PORT", "28814")),
            user=os.environ.get("SEEKDB_USER", "root"),
            password=os.environ.get("SEEKDB_PASSWORD", ""),
            database=os.environ.get("SEEKDB_DATABASE", "minimax_sdd"),
        )
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,63}", config.database):
            raise ValueError("数据库名称无效")
        return config

    def connect(self, *, select_database: bool = True):
        return pymysql.connect(
            host=self.host,
            port=self.port,
            user=self.user,
            password=self.password,
            database=self.database if select_database else None,
            charset="utf8mb4",
            autocommit=False,
            cursorclass=pymysql.cursors.DictCursor,
            connect_timeout=10,
            read_timeout=30,
            write_timeout=30,
        )


class SeekDBStore:
    def __init__(self, config: DatabaseConfig):
        self.config = config

    @contextmanager
    def transaction(self):
        connection = self.config.connect()
        try:
            with connection.cursor() as cursor:
                yield cursor
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> dict:
        connection = self.config.connect(select_database=False)
        try:
            with connection.cursor() as cursor:
                cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{self.config.database}` CHARACTER SET utf8mb4")
            connection.commit()
        finally:
            connection.close()
        with self.transaction() as cursor:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS sdd_projects (
                    project_id VARCHAR(96) PRIMARY KEY, generation CHAR(64) NOT NULL
                )""")
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS sdd_documents (
                    project_id VARCHAR(96) NOT NULL, document_id CHAR(64) NOT NULL,
                    generation CHAR(64) NOT NULL, kind VARCHAR(16) NOT NULL,
                    path VARCHAR(1024) NOT NULL, symbol VARCHAR(2048) NOT NULL,
                    start_line INT NOT NULL, end_line INT NOT NULL,
                    source_sha256 CHAR(64) NOT NULL, content MEDIUMTEXT NOT NULL,
                    search_text MEDIUMTEXT NOT NULL,
                    PRIMARY KEY(project_id, document_id)
                )""")
            cursor.execute("SELECT VERSION() AS version")
            version = cursor.fetchone()["version"]
        return {"database": self.config.database, "server_version": version}

    def import_project(self, project: Project) -> dict:
        # Validate the entire snapshot before this transaction. Lock by project so
        # readers see either the previous complete generation or the new one.
        with self.transaction() as cursor:
            cursor.execute(
                "INSERT INTO sdd_projects(project_id, generation) VALUES (%s,%s) "
                "ON DUPLICATE KEY UPDATE project_id=VALUES(project_id)",
                (project.project_id, project.generation),
            )
            cursor.execute("SELECT generation FROM sdd_projects WHERE project_id=%s FOR UPDATE", (project.project_id,))
            cursor.execute("DELETE FROM sdd_documents WHERE project_id=%s", (project.project_id,))
            cursor.executemany(
                "INSERT INTO sdd_documents "
                "(project_id, document_id, generation, kind, path, symbol, start_line, end_line, "
                "source_sha256, content, search_text) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                [
                    (
                        project.project_id,
                        doc.document_id,
                        project.generation,
                        doc.kind,
                        doc.path,
                        doc.symbol,
                        doc.start_line,
                        doc.end_line,
                        doc.source_sha256,
                        doc.content,
                        f"{doc.path}\n{doc.symbol}\n{doc.content}",
                    )
                    for doc in project.documents
                ],
            )
            cursor.execute(
                "UPDATE sdd_projects SET generation=%s WHERE project_id=%s",
                (project.generation, project.project_id),
            )
        return {"project_id": project.project_id, "generation": project.generation, "documents": len(project.documents)}

    def select(self, project_id: str, query: str, *, per_kind: int = 8) -> tuple[list[dict], dict]:
        terms = query_terms(query)
        if not 1 <= per_kind <= 20:
            raise ValueError("per_kind 必须位于 1—20")
        score = " + ".join("CASE WHEN INSTR(LOWER(d.search_text), %s)>0 THEN 1 ELSE 0 END" for _ in terms)
        # Parameters carry all task text; only a validated count changes SQL shape.
        sql = (
            f"SELECT d.*, ({score}) AS relevance FROM sdd_documents d "
            "JOIN sdd_projects p ON p.project_id=d.project_id AND p.generation=d.generation "
            "WHERE d.project_id=%s HAVING relevance>0 ORDER BY relevance DESC, d.path, d.start_line"
        )
        with self.transaction() as cursor:
            cursor.execute(sql, (*terms, project_id))
            candidates = cursor.fetchall()
        selected = []
        counts = {"spec": 0, "code": 0, "test": 0}
        for row in candidates:
            kind = row["kind"]
            if counts[kind] < per_kind:
                selected.append({key: value for key, value in row.items() if key != "search_text"})
                counts[kind] += 1
        if not all(counts.values()):
            raise ValueError(f"检索缺少必要类别，请检查工程是否已导入或补充查询词：{counts}")
        return selected, {
            "backend": "seekdb",
            "database": self.config.database,
            "sql": sql,
            "parameters": [*terms, project_id],
            "matched_candidates": len(candidates),
            "selected_by_kind": counts,
        }

    def inventory(self, project_id: str) -> list[dict]:
        with self.transaction() as cursor:
            cursor.execute(
                "SELECT kind,path,symbol,source_sha256,generation FROM sdd_documents "
                "WHERE project_id=%s ORDER BY kind,path,symbol",
                (project_id,),
            )
            return list(cursor.fetchall())


def row_document(row: dict) -> Document:
    return Document(**{key: row[key] for key in Document.__dataclass_fields__})
