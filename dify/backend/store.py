"""Transactional seekdb state, discovered evidence, and idempotent turn receipts."""

import hashlib
import json
import os
import re
from contextlib import contextmanager

import pymysql
from pymysql.cursors import DictCursor

from .game import fresh_state, public_view, transition


class RequestConflict(Exception):
    pass


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class Store:
    def __init__(self, case):
        self.case = case
        self.database = os.getenv("SEEKDB_DATABASE", "echo_archive")
        if not re.fullmatch(r"echo_archive(?:_[a-z0-9]+)?", self.database):
            raise ValueError("SEEKDB_DATABASE must be echo_archive or echo_archive_<lowercase alphanumeric>")
        self.options = {"host": os.getenv("SEEKDB_HOST", "127.0.0.1"),
                        "port": int(os.getenv("SEEKDB_PORT", "28812")),
                        "user": os.getenv("SEEKDB_USER", "root"),
                        "password": os.getenv("SEEKDB_PASSWORD", ""),
                        "charset": "utf8mb4", "cursorclass": DictCursor,
                        "connect_timeout": 5, "read_timeout": 15, "write_timeout": 15, "autocommit": False}

    @contextmanager
    def connection(self, *, database=True):
        connection = pymysql.connect(**self.options, **({"database": self.database} if database else {}))
        try:
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self):
        with self.connection(database=False) as connection, connection.cursor() as cursor:
            cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{self.database}` CHARACTER SET utf8mb4")
        with self.connection() as connection, connection.cursor() as cursor:
            cursor.execute("""CREATE TABLE IF NOT EXISTS echo_players (
                player_key VARCHAR(64) PRIMARY KEY, state_json LONGTEXT NOT NULL, version BIGINT NOT NULL DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP)""")
            cursor.execute("""CREATE TABLE IF NOT EXISTS echo_evidence (
                case_id VARCHAR(64) NOT NULL, evidence_id VARCHAR(64) NOT NULL, label VARCHAR(128) NOT NULL,
                fact_text TEXT NOT NULL, PRIMARY KEY(case_id,evidence_id))""")
            cursor.execute("""CREATE TABLE IF NOT EXISTS echo_turns (
                player_key VARCHAR(64) NOT NULL, request_id VARCHAR(128) NOT NULL, request_hash VARCHAR(64) NOT NULL,
                action VARCHAR(24) NOT NULL, target VARCHAR(64) NOT NULL, result_json LONGTEXT NOT NULL,
                state_version BIGINT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(player_key,request_id))""")
            for clue in self.case["evidence"]:
                cursor.execute("""INSERT INTO echo_evidence(case_id,evidence_id,label,fact_text) VALUES (%s,%s,%s,%s)
                    ON DUPLICATE KEY UPDATE label=VALUES(label),fact_text=VALUES(fact_text)""",
                               (self.case["id"], clue["id"], clue["label"], clue["text"]))

    def health(self):
        with self.connection() as connection, connection.cursor() as cursor:
            cursor.execute("SELECT VERSION() AS version")
            version = cursor.fetchone()["version"]
            cursor.execute("SELECT COUNT(*) AS total FROM echo_evidence WHERE case_id=%s", (self.case["id"],))
            return {"status": "ok", "database": "seekdb", "server_version": version,
                    "seeded_records": cursor.fetchone()["total"], "case_id": self.case["id"]}

    def turn(self, payload):
        player = hashlib.sha256(encode([self.case["id"], payload["user_id"], payload["slot"]]).encode()).hexdigest()
        digest = hashlib.sha256(encode(payload).encode()).hexdigest()
        with self.connection() as connection, connection.cursor() as cursor:
            cursor.execute("INSERT IGNORE INTO echo_players(player_key,state_json) VALUES(%s,%s)",
                           (player, encode(fresh_state(self.case))))
            # A player row serializes concurrent turns and their receipts in the same transaction.
            cursor.execute("SELECT state_json,version FROM echo_players WHERE player_key=%s FOR UPDATE", (player,))
            row = cursor.fetchone()
            cursor.execute("SELECT request_hash,result_json FROM echo_turns WHERE player_key=%s AND request_id=%s",
                           (player, payload["request_id"]))
            receipt = cursor.fetchone()
            if receipt:
                if receipt["request_hash"] != digest:
                    raise RequestConflict("同一 request_id 对应了不同的行动，请使用新的请求编号。")
                return json.loads(receipt["result_json"])
            state, event = transition(self.case, json.loads(row["state_json"]), payload["action"], payload["target"])
            # Player-facing facts come from an actual seekdb query, restricted to discoveries.
            known = state["known"]
            facts = []
            if known:
                placeholders = ",".join(["%s"] * len(known))
                cursor.execute(f"SELECT evidence_id AS id,label,fact_text AS text FROM echo_evidence "
                               f"WHERE case_id=%s AND evidence_id IN ({placeholders})", (self.case["id"], *known))
                rows = {r["id"]: r for r in cursor.fetchall()}
                facts = [rows[k] for k in known]
            result = public_view(self.case, state, event, facts)
            if payload["action"] == "notes":
                result["event"] += "\n\n" + ("\n\n".join("【" + r["label"] + "】" + r["text"] for r in facts) or "还没有已发现的证据。")
            version = row["version"] + 1
            result.update(state_version=version, request_id=payload["request_id"], player_ref=player[:12])
            cursor.execute("UPDATE echo_players SET state_json=%s,version=%s WHERE player_key=%s",
                           (encode(state), version, player))
            cursor.execute("""INSERT INTO echo_turns(player_key,request_id,request_hash,action,target,result_json,state_version)
                            VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                           (player, payload["request_id"], digest, payload["action"], payload["target"], encode(result), version))
            return result
