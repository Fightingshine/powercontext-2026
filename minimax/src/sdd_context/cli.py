"""JSON CLI: import, context selection, inventory, state-save and state-read."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from contextlib import redirect_stdout
from pathlib import Path

import pymysql

from .context import prepare_context
from .project import json_text, load_project
from .state import task_state
from .store import DatabaseConfig, SeekDBStore


def load_environment(path: Path) -> None:
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            key, separator, value = line.partition("=")
            if not separator or not key.strip().replace("_", "").isalnum():
                raise ValueError(".env 存在无效配置行")
            os.environ.setdefault(key.strip(), value.strip())


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="SDD 工程上下文模块；真实模型任务入口为 scripts/run_minimax.py")
    root.add_argument("--env-file", type=Path, default=Path(".env"))
    sub = root.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db")
    for name in ("import", "inventory", "context", "state-save", "state-read"):
        command = sub.add_parser(name)
        command.add_argument("--project", type=Path, required=True)
        if name in {"context", "state-save", "state-read"}:
            command.add_argument("--state-dir", type=Path, default=Path(".runtime/state"))
        if name == "context":
            command.add_argument("--task", type=Path, required=True)
            command.add_argument("--max-bytes", type=int, default=64_000)
        if name in {"state-save", "state-read"}:
            command.add_argument("--task-id", required=True)
        if name == "state-save":
            command.add_argument("--record", type=Path, required=True)
    return root


def execute(args: argparse.Namespace) -> dict | list:
    load_environment(args.env_file)
    if args.command in {"state-save", "state-read"}:
        project = load_project(args.project)
        record = json.loads(args.record.read_text(encoding="utf-8")) if args.command == "state-save" else None
        return asyncio.run(task_state(args.state_dir, project.project_id, args.task_id, record))
    store = SeekDBStore(DatabaseConfig.from_env())
    if args.command == "init-db":
        return store.initialize()
    if args.command == "import":
        return store.import_project(load_project(args.project))
    if args.command == "inventory":
        return store.inventory(load_project(args.project).project_id)
    return prepare_context(
        store, args.project, json.loads(args.task.read_text(encoding="utf-8")), args.state_dir, max_bytes=args.max_bytes
    )


def main() -> int:
    args = parser().parse_args()
    try:
        with redirect_stdout(sys.stderr):
            result = execute(args)
    except pymysql.MySQLError:
        print(json_text({"error": "seekdb 操作失败，请检查服务、权限和本地配置"}), file=sys.stderr)
        return 2
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(json_text({"error": str(error)}), file=sys.stderr)
        return 2
    print(json_text(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
