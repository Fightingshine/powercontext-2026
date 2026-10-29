"""Independently replay the six published requirements from a fixed Git archive.

Requires Git, uv and Docker Compose. This creates and removes only its own
temporary seekdb project/volume and never calls the model or copies its key.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import tarfile
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def review(output: Path, revision: str) -> dict:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    logs = output / "logs"
    logs.mkdir()
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("MINIMAX_", "ANTHROPIC_", "SEEKDB_")) and key not in {"VIRTUAL_ENV", "PYTHONPATH"}
    }
    environment["UV_CACHE_DIR"] = str(output / "fresh-uv-cache")
    report = {"source_revision": revision, "model_requests": 0, "commands": [], "criteria": {}, "materials": {}}
    project_name = "minimax-acceptance-" + uuid.uuid4().hex[:10]
    compose = None

    def run(name, command, *, cwd=None, expected=0):
        result = subprocess.run(command, cwd=cwd, env=environment, capture_output=True, text=True, timeout=300)
        (logs / f"{name}.stdout.txt").write_text(result.stdout, encoding="utf-8")
        (logs / f"{name}.stderr.txt").write_text(result.stderr, encoding="utf-8")
        report["commands"].append({"name": name, "command": command, "exit_code": result.returncode})
        check(result.returncode == expected, f"{name} 退出码 {result.returncode}，预期 {expected}；见本轮日志")
        print(name, "passed", flush=True)
        return result.stdout

    try:
        archive = output / "source.tar"
        with archive.open("wb") as stream:
            subprocess.run(["git", "archive", revision, "minimax"], cwd=ROOT.parent, stdout=stream, check=True)
        source = output / "source"
        source.mkdir()
        with tarfile.open(archive) as stream:
            stream.extractall(source, filter="data")
        app = source / "minimax"
        check(not (app / ".env").exists() and not (app / ".env.minimax").exists(), "提交源码包含真实配置文件")
        check(not (app / ".venv").exists() and not list(app.rglob("powercontext.db")), "提交依赖未交付的运行状态")
        report["source_archive_sha256"] = sha(archive)
        report["clean_start"] = {"archive_only": True, "copied_venv": False, "copied_keys": False, "fresh_cache": True}
        run("01-install", ["uv", "sync", "--frozen", "--python", "3.12"], cwd=app)
        python = str(app / ".venv/bin/python")
        password = secrets.token_urlsafe(32)
        environment.update(SEEKDB_PASSWORD=password, SEEKDB_DATABASE="minimax_acceptance", SEEKDB_HOST="127.0.0.1")
        override = output / "compose.override.yaml"
        override.write_text(
            'services:\n  seekdb:\n    ports: !override\n      - "127.0.0.1::2881"\n    restart: "no"\n'
        )
        compose = ["docker", "compose", "-p", project_name, "-f", str(app / "compose.yaml"), "-f", str(override)]
        run("02-new-database", [*compose, "up", "-d", "--wait", "--wait-timeout", "180"], cwd=app)
        address = run("03-port", [*compose, "port", "seekdb", "2881"], cwd=app).strip()
        environment["SEEKDB_PORT"] = address.rsplit(":", 1)[1]
        descriptor = os.open(app / ".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(
                "\n".join(f"{key}={value}" for key, value in environment.items() if key.startswith("SEEKDB_")) + "\n"
            )
        report["clean_start"].update(database_project=project_name, fresh_database_volume=True)

        def cli(name, arguments, expected=0):
            text = run(name, [python, "-m", "sdd_context.cli", *arguments], cwd=app, expected=expected)
            return json.loads(text) if text.strip() else None

        cli("04-init", ["init-db"])
        # No existing data or projection may satisfy the database requirement.
        db_probe = """import json
from sdd_context.store import DatabaseConfig
c=DatabaseConfig.from_env().connect()
with c.cursor() as q:
 q.execute('SELECT COUNT(*) AS count FROM sdd_documents')
 print(json.dumps(q.fetchone()))
c.close()
"""
        count = json.loads(run("05-empty-database", [python, "-c", db_probe], cwd=app))["count"]
        check(count == 0, "独立数据库并非空数据开始")
        business = output / "business"
        shutil.copytree(app / "sample/project", business)
        common = ["--project", str(business)]
        task = json.loads((business / "task.json").read_text())
        state_dir = output / "fresh-state"
        state_args = [*common, "--task-id", task["task_id"], "--state-dir", str(state_dir)]
        context_args = [*common, "--task", str(business / "task.json"), "--state-dir", str(state_dir)]
        cli("06-import", ["import", *common])
        empty = cli("07-empty-state", ["state-read", *state_args])
        check(empty["state"] is None, "PowerContext 非空状态开始")
        initial = cli("08-context", ["context", *context_args])
        expected = json.loads((app / "sample/expected_context.json").read_text())
        for symbol in expected["required_spec_symbols"]:
            check(
                any(row["kind"] == "spec" and row["symbol"].startswith(symbol) for row in initial["sources"]),
                f"缺少必要规格 {symbol}",
            )
        for kind in ("code", "test"):
            paths = {row["path"] for row in initial["sources"] if row["kind"] == kind}
            check(set(expected[f"required_{kind}_paths"]) <= paths, f"缺少必要 {kind} 来源")
        for row in initial["sources"]:
            path = business / row["path"]
            check(sha(path) == row["source_sha256"], "来源文件哈希不符")
            excerpt = "".join(
                path.read_bytes().decode().splitlines(keepends=True)[row["start_line"] - 1 : row["end_line"]]
            )
            check(excerpt == row["content"], "来源行号或正文不符")

        trace_path = output / "initial-context.json"
        trace_path.write_text(json.dumps(initial, ensure_ascii=False))
        direct = """import json,sys,hashlib
from sdd_context.store import DatabaseConfig
p=json.load(open(sys.argv[1]))
c=DatabaseConfig.from_env().connect()
with c.cursor() as q:
 q.execute(p['retrieval']['sql'],p['retrieval']['parameters'])
 rows=q.fetchall()
 expected={r['document_id']:r for r in p['sources']}
 selected={r['document_id']:r for r in rows if r['document_id'] in expected}
 assert len(selected)==len(expected)==9
 for key,value in selected.items():
  for field in ('content','path','symbol','source_sha256'):
   assert value[field]==expected[key][field]
  assert value['generation']==p['generation']
 print(json.dumps({'matched_rows':len(rows),'verified_selected_rows':len(selected)}))
c.close()
"""
        database = json.loads(run("09-direct-sql", [python, "-c", direct, str(trace_path)], cwd=app))
        record_root = app / "evidence/minimax-live-20261030"
        model_audit = json.loads(
            run("10-model-record", [python, "scripts/audit_minimax.py", str(record_root)], cwd=app)
        )
        run(
            "11-fixed-tests",
            [
                python,
                "scripts/verify_sample.py",
                "--candidate",
                str(record_root / "model/service.py"),
                "--output",
                str(output / "fixed-tests"),
            ],
            cwd=app,
        )
        fixed = json.loads((output / "fixed-tests/summary.json").read_text())
        check(fixed["passed"] and fixed["before_target"]["failures"] == 7, "真实模型产物固定测试失败")
        candidate = record_root / "model/service.py"
        check(sha(candidate) == sha(output / "fixed-tests/after/ticket_app/service.py"), "重测文件不等于模型代码")
        shutil.copyfile(candidate, business / "ticket_app/service.py")
        cli("12-import-modified", ["import", *common])
        record = {
            "done": ["模型真实产物已重测，目标 16/16、前后回归 14/14"],
            "todo": ["本轮验收已完成，等待队长审阅固定提交"],
            "verification": [
                {key: fixed[name][key] for key in ("command", "exit_code", "code_sha256")}
                for name in ("before_target", "after_target", "after_regression")
            ],
        }
        record_path = output / "actual-record.json"
        record_path.write_text(json.dumps(record, ensure_ascii=False))
        saved = cli("13-save-state", ["state-save", *state_args, "--record", str(record_path)])
        read = cli("14-restart-read", ["state-read", *state_args])
        resumed = cli("15-resumed-context", ["context", *context_args])
        process_ids = [saved["process_id"], read["process_id"], resumed["task_state"]["process_id"]]
        check(len(set(process_ids)) == 3, "没有在三个不同进程中执行")
        check(saved["state"] == read["state"] == resumed["task_state"]["state"] == record, "重启后状态不一致")
        check(resumed["next_actions"] == record["todo"], "状态未参与后续上下文")
        citation_path = output / "saved-state.json"
        citation_path.write_text(json.dumps(saved, ensure_ascii=False))
        native = """import asyncio,json,sys
from pathlib import Path
from powercontext.artifacts import MemoryCitation
from powercontext.builtin.persistence.sqlite import SQLiteConfig
from powercontext.builtin.runtime import BuiltinConfig,GetMemoryEntryRequest,open_builtin_runtime
async def main():
 path=Path(sys.argv[1]); saved=json.load(open(sys.argv[2])); expected=json.load(open(sys.argv[3]))
 cfg=BuiltinConfig(database=SQLiteConfig(url=f'sqlite+aiosqlite:///{path / "powercontext.db"}'))
 async with open_builtin_runtime(cfg,scheduler_path=path/'scheduler.db') as runtime:
  citation=MemoryCitation.model_validate(saved['citation'])
  item=await runtime.memory.for_scope(saved['scope_id']).get(GetMemoryEntryRequest(citation=citation))
  assert json.loads(item.entry.text)==expected
  print(json.dumps({'native_powercontext_read':True,'scope_id':saved['scope_id']}))
asyncio.run(main())
"""
        run(
            "16-native-powercontext",
            [python, "-c", native, str(state_dir), str(citation_path), str(record_path)],
            cwd=app,
        )
        spec = business / "specs/tickets.md"
        nonce = "SPEC-AUDIT-" + uuid.uuid4().hex
        spec.write_text(spec.read_text().replace("0—100", "0—37") + "\n" + nonce + "\n")
        cli("17-stale-rejected", ["context", *context_args], expected=2)
        stale = json.loads((logs / "17-stale-rejected.stderr.txt").read_text())
        check("重新 import" in stale["error"], "规格变更拒绝原因不正确")
        cli("18-reimport-spec", ["import", *common])
        updated = cli("19-new-spec-context", ["context", *context_args])
        specs = "\n".join(row["content"] for row in updated["sources"] if row["kind"] == "spec")
        check("0—37" in specs and nonce in specs and "0—100" not in specs, "更新后没有使用实际新规格")
        environment["RUN_SEEKDB_TESTS"] = "1"
        run(
            "20-modules",
            [
                python,
                "-m",
                "pytest",
                "-q",
                "--basetemp=" + str(output / "pytest-temp"),
                "--junitxml=" + str(output / "module-tests.xml"),
            ],
            cwd=app,
        )
        tree = ET.parse(output / "module-tests.xml")
        check(
            len(tree.findall(".//testcase")) == 43
            and not tree.findall(".//failure")
            and not tree.findall(".//error")
            and not tree.findall(".//skipped"),
            "模块测试未全部通过",
        )
        environment["PYTHONPATH"] = str(business)
        actual_cli = json.loads(
            run(
                "21-business-cli",
                [python, "-m", "ticket_app", "--status", "open,done", "--offset", "1", "--limit", "2"],
                cwd=app,
            )
        )
        check([row["id"] for row in actual_cli] == [2, 4], "修改后的实际业务 CLI 行为错误")
        for path in [
            "README.md",
            "TECHNICAL_NOTE.md",
            "output/pdf/MiniMax_技术说明.pdf",
            "uv.lock",
            "compose.yaml",
            "scripts/run_minimax.py",
            "src/sdd_context/context.py",
            "src/sdd_context/state.py",
            "sample/expected_context.json",
            "sample/project/task.json",
            "sample/project/project.json",
            "evidence/minimax-live-20261030/model/request.json",
            "evidence/minimax-live-20261030/model/response.json",
            "evidence/minimax-live-20261030/provenance.json",
            "evidence/minimax-live-20261030/verification/code.diff",
            "evidence/minimax-live-20261030/verified-record.json",
            "evidence/minimax-live-20261030/09-resumed-context.stdout.json",
        ]:
            check((app / path).is_file(), f"交付材料缺失：{path}")
            report["materials"][path] = sha(app / path)
        pdf = app / "output/pdf/MiniMax_技术说明.pdf"
        check(len(re.findall(rb"/Type\s*/Page\b", pdf.read_bytes())) == 1, "技术说明不是一页")
        report["criteria"] = {
            "能够运行": {"passed": True, "proof": "clean archive, fresh cache/venv/database, actual CLI"},
            "MiniMax实际参与": {"passed": True, "response_id": model_audit["response_id"], "new_requests": 0},
            "上下文正确": {"passed": True, "sources": len(initial["sources"]), "independent_spec_limit": 37},
            "数据库实际参与": {"passed": True, **database},
            "状态能够复用": {"passed": True, "process_ids": process_ids, "native_sdk_read": True},
            "代码修改有效": {"passed": True, "before_failures": 7, "target_passed": 16, "regression_passed": 14},
        }
        report.update(
            passed=True, mandatory_passed=6, mandatory_total=6, module_tests_passed=43, materials_complete=True
        )
    except Exception as error:
        report.update(passed=False, failure=str(error))
        raise
    finally:
        if compose is not None:
            cleanup = subprocess.run([*compose, "down", "--volumes"], env=environment, capture_output=True, text=True)
            (logs / "cleanup.stdout.txt").write_text(cleanup.stdout, encoding="utf-8")
            (logs / "cleanup.stderr.txt").write_text(cleanup.stderr, encoding="utf-8")
            report["temporary_database_cleanup_exit_code"] = cleanup.returncode
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--revision", default="HEAD")
    arguments = parser.parse_args()
    resolved = subprocess.check_output(["git", "rev-parse", arguments.revision], cwd=ROOT.parent, text=True).strip()
    result = review(arguments.output, resolved)
    print(
        json.dumps(
            {"passed": result["passed"], "mandatory_passed": result["mandatory_passed"], "source_revision": resolved},
            ensure_ascii=False,
        )
    )
