"""命令行入口：``python -m sddctx <子命令>``。

子命令一览::

    import                把业务工程的规格/代码/测试导入 seekdb 索引
    context               组装开发上下文（JSON 或 Markdown）
    state save            把任务状态写入 PowerContext
    state show            读取任务状态（重启模块后依然可用）
    state list            列出全部任务状态
    patch                 用 MiniMax 生成补丁（可选择直接落地）
    apply                 落地一份已保存的模型响应
    status                查看 seekdb / PowerContext / MiniMax 三方状态
    sql                   对索引执行一条只读 SELECT
    reset                 清空本地索引与 scope 缓存
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import config
from .context import build_context, check_required
from .evidence import EvidenceLog
from .importer import import_project
from .memory import MemoryClient, PowerContextError
from .minimax_client import MiniMaxClient, MiniMaxError, save_record
from .patcher import apply_changes, combined_diff, extract_changes, render_diff
from .prompts import SYSTEM_PROMPT
from .store import MaterialStore, SeekdbUnavailable

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_REQUIREMENT = 3


def _dump(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _project_root(args: argparse.Namespace) -> Path:
    return Path(getattr(args, "project_root", None) or config.BUSINESS_ROOT).resolve()


def _refresh_index(project_root: Path, project: str, log: EvidenceLog) -> None:
    with MaterialStore() as store:
        summary = import_project(store, project_root, project)
    log.event("seekdb.refresh", summary="补丁落地后同步工程索引", **summary)


# --------------------------------------------------------------------- import
def cmd_import(args: argparse.Namespace) -> int:
    log = EvidenceLog()
    try:
        with MaterialStore() as store:
            summary = import_project(store, _project_root(args), args.project)
            log.event(
                "seekdb.import",
                summary=f"写入 {summary['written']} 条资料条目：{summary['by_kind']}",
                **summary,
            )
            log.event("seekdb.statements", count=len(store.statements), last=store.statements[-1])
        _dump(summary)
        return EXIT_OK
    except SeekdbUnavailable as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_ERROR
    finally:
        log.close()


# -------------------------------------------------------------------- context
def cmd_context(args: argparse.Namespace) -> int:
    log = EvidenceLog()
    try:
        with MaterialStore() as store:
            context = build_context(
                task_text=args.task,
                task_id=args.task_id,
                project=args.project,
                store=store,
                top_k=args.top_k,
                extra_candidates=args.extra,
                use_state=not args.no_state,
                project_root=_project_root(args),
            )
            log.event(
                "context.build",
                summary=(
                    f"规格 {context['counts']['specs']} 条 / 代码 {context['counts']['code']} 条 / "
                    f"测试 {context['counts']['tests']} 条"
                ),
                counts=context["counts"],
                state_found=bool(context.get("state")),
                db_statement_count=context["db"]["statement_count"],
            )
            for statement in context["db"]["statements"]:
                flat = " ".join(statement.split())
                log.event(
                    "seekdb.query",
                    summary=flat[:200] + ("…" if len(flat) > 200 else ""),
                    sql=flat,
                )
    except (SeekdbUnavailable, OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        log.close()
        return EXIT_ERROR
    except PowerContextError as exc:
        print(f"警告：PowerContext 不可用（{exc}）", file=sys.stderr)

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(context, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"上下文已写入 {out}", file=sys.stderr)

    if args.md_out:
        md_out = Path(args.md_out)
        md_out.parent.mkdir(parents=True, exist_ok=True)
        md_out.write_text(context["markdown"], encoding="utf-8")
        print(f"Markdown 上下文已写入 {md_out}", file=sys.stderr)

    if args.require:
        required = _read_json(args.require)
        missing = check_required(context, required)
        if missing:
            print("以下必需来源未出现在上下文中：", file=sys.stderr)
            for item in missing:
                print(f"  - {item}", file=sys.stderr)
            log.event("context.require_failed", missing=missing)
            log.close()
            return EXIT_REQUIREMENT
        log.event("context.require_ok", required=required)

    if args.format == "md":
        print(context["markdown"])
    else:
        _dump(context)
    log.close()
    return EXIT_OK


# ---------------------------------------------------------------------- state
def cmd_state_save(args: argparse.Namespace) -> int:
    log = EvidenceLog()
    try:
        payload = _read_json(args.file)
        task_id = args.task_id or payload.get("task_id")
        if not task_id:
            print("错误：任务状态缺少 task_id", file=sys.stderr)
            return EXIT_ERROR
        payload["task_id"] = task_id
        client = MemoryClient()
        response = client.remember(task_id, payload)
        log.event(
            "powercontext.remember",
            summary=f"写入任务状态 {task_id}",
            task_id=task_id,
            scope_id=client.scope_id,
            records=response.get("records"),
        )
        _dump({"task_id": task_id, "scope_id": client.scope_id, "response": response})
        return EXIT_OK
    except (PowerContextError, OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_ERROR
    finally:
        log.close()


def cmd_state_show(args: argparse.Namespace) -> int:
    log = EvidenceLog()
    try:
        client = MemoryClient()
        state = client.get_state(args.task_id)
        log.event(
            "powercontext.list",
            summary=f"读取任务状态 {args.task_id}：" + ("命中" if state else "未命中"),
            task_id=args.task_id,
            found=bool(state),
            scope_id=client.scope_id,
        )
        if state is None:
            print(f"未找到任务 {args.task_id} 的状态记录", file=sys.stderr)
            return EXIT_ERROR
        _dump(state)
        return EXIT_OK
    except PowerContextError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_ERROR
    finally:
        log.close()


def cmd_state_list(args: argparse.Namespace) -> int:
    log = EvidenceLog()
    try:
        client = MemoryClient()
        states = client.list_states()
        log.event("powercontext.list", summary=f"列出 {len(states)} 条任务状态")
        _dump(states)
        return EXIT_OK
    except PowerContextError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_ERROR
    finally:
        log.close()


# ---------------------------------------------------------------------- patch
def cmd_patch(args: argparse.Namespace) -> int:
    log = EvidenceLog()
    rounds: list[dict[str, Any]] = []
    feedback = ""
    try:
        system = SYSTEM_PROMPT

        client = MiniMaxClient()
        if args.replay:
            record = _read_json(args.replay)
            text = record.get("response", {}).get("text") or record.get("text") or ""
            if not text:
                print("错误：回放文件里没有可用的模型输出文本", file=sys.stderr)
                return EXIT_ERROR
            record.setdefault("model", client.model)
            record["replayed_from"] = str(args.replay)
            log.event(
                "minimax.replay",
                summary=(
                    f"回放已保存的 MiniMax 响应记录：{args.replay}"
                    f"（记录中的调用元信息原样保留，产物写入 .replay 文件，不覆盖真实调用的 canonical 证据）"
                ),
                model=record.get("model"),
                url=record.get("url"),
            )
            max_rounds = 1
        else:
            if not client.configured:
                print(
                    "错误：MiniMax 未配置。请设置 MINIMAX_BASE_URL 与 MINIMAX_API_KEY 后重试，"
                    "或用 `--replay <文件>` 复现已保存的模型响应。",
                    file=sys.stderr,
                )
                return EXIT_ERROR
            max_rounds = max(1, args.max_rounds)

        project_root = _project_root(args)
        applied_files: list[str] = []
        final_record: dict[str, Any] | None = None
        originals: dict[str, str] = {}

        task_key = args.task_id or "task"
        # 回放模式产出的产物一律加 .replay 后缀：真实 API 调用留下的
        # canonical 调用记录（minimax-call-<task>.json）与 rounds-<task>.json
        # 是"真实参与"的第一手证据，任何回放都不允许覆盖它们。
        suffix = ".replay" if args.replay else ""

        for round_index in range(1, max_rounds + 1):
            # 每轮都重新组装上下文：上一轮落地并重新导入索引后，
            # 索引里已经是改过的代码，下一轮模型看到的是最新状态而不是最初状态。
            with MaterialStore() as store:
                context = build_context(
                    task_text=args.task,
                    task_id=args.task_id,
                    project=args.project,
                    store=store,
                    top_k=args.top_k,
                    extra_candidates=args.extra,
                    use_state=not args.no_state,
                    project_root=project_root,
                )

            prompt = context["markdown"]
            if feedback:
                prompt = (
                    prompt
                    + "\n\n## 上一轮修改的验证结果（未通过）\n\n"
                    + "下面是执行验证命令得到的输出，请据此修正上一轮的改动：\n\n"
                    + "```\n"
                    + feedback
                    + "\n```\n"
                )

            if args.replay:
                record = _read_json(args.replay)
                text = record.get("response", {}).get("text") or record.get("text") or ""
                record.setdefault("model", client.model)
                record["replayed_from"] = str(args.replay)
            else:
                log.event(
                    "minimax.request",
                    summary=f"第 {round_index} 轮调用 MiniMax（{client.model}）",
                    url=client.base_url,
                    model=client.model,
                    api_style=client.style,
                    round=round_index,
                    context_chars=len(prompt),
                    has_feedback=bool(feedback),
                )
                record = client.complete(system, prompt, max_tokens=args.max_tokens)

            record_name = (
                f"minimax-replay-{task_key}-round{round_index}"
                if args.replay
                else f"minimax-{task_key}-round{round_index}"
            )
            path = save_record(record, name=record_name)
            log.event(
                "minimax.response",
                summary=f"第 {round_index} 轮模型响应 {len(record['response']['text'])} 字符",
                model=record["model"],
                usage=record["response"].get("usage"),
                record=str(path),
            )

            changes = extract_changes(record["response"]["text"])
            if not changes:
                print("错误：未能从模型输出中解析出文件改动", file=sys.stderr)
                return EXIT_ERROR

            # 记录改动前的原始内容，最后据此生成"原始 → 最终"的完整差异
            for relative in changes:
                if relative not in originals:
                    target = project_root / relative
                    originals[relative] = (
                        target.read_text(encoding="utf-8") if target.exists() else ""
                    )

            result = apply_changes(project_root, changes, dry_run=args.dry_run)
            if not args.dry_run:
                # Sync both successful and failed rounds, including calls without
                # a verification command, before another context can be read.
                _refresh_index(project_root, args.project, log)
            applied_files = sorted(changes)
            final_record = record

            response_text_path = (
                config.EVIDENCE_DIR / "minimax" / f"minimax-response-{task_key}{suffix}.txt"
            )
            response_text_path.parent.mkdir(parents=True, exist_ok=True)
            response_text_path.write_text(record["response"]["text"], encoding="utf-8")

            round_info: dict[str, Any] = {
                "round": round_index,
                "model": record["model"],
                "record": str(path),
                "changed_files": applied_files,
                "usage": record["response"].get("usage"),
            }

            if not args.verify_cmd:
                rounds.append(round_info)
                break

            verify = subprocess.run(
                args.verify_cmd,
                shell=True,
                cwd=str(project_root),
                capture_output=True,
                text=True,
            )
            output = ((verify.stdout or "") + (verify.stderr or "")).strip()
            round_info["verify_command"] = args.verify_cmd
            round_info["verify_exit_code"] = verify.returncode
            round_info["verify_output_tail"] = output[-4000:]
            log.event(
                "patch.verify",
                summary=f"第 {round_index} 轮验证退出码 {verify.returncode}",
                round=round_index,
                command=args.verify_cmd,
                exit_code=verify.returncode,
            )
            rounds.append(round_info)

            if verify.returncode == 0:
                break

            feedback = output[-6000:]
            log.event(
                "patch.feedback",
                summary=f"第 {round_index} 轮验证未通过，把结果回灌给模型",
                round=round_index,
            )

        diff_path = Path(args.diff_out) if args.diff_out else (
            config.EVIDENCE_DIR / "diffs" / f"{args.task_id or 'task'}.diff"
        )
        diff_path.parent.mkdir(parents=True, exist_ok=True)
        final_diff = ""
        for relative in sorted(originals):
            target = project_root / relative
            after = target.read_text(encoding="utf-8") if target.exists() else ""
            final_diff += render_diff(relative, originals[relative], after)
        diff_path.write_text(final_diff, encoding="utf-8")

        rounds_path = config.EVIDENCE_DIR / "minimax" / f"rounds-{task_key}{suffix}.json"
        rounds_path.write_text(
            json.dumps(rounds, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        # 统一的调用记录：最终一轮的完整请求与响应，外加多轮修正过程。
        # 真实调用模式下写 canonical 文件；回放模式写 .replay 变体，
        # 保留回放源里的 url / 服务端原始报文等真实调用的元信息。
        if final_record is not None:
            canonical = dict(final_record)
            canonical["rounds"] = rounds
            if args.replay:
                canonical["replayed_from"] = str(args.replay)
            canonical_path = (
                config.EVIDENCE_DIR / "minimax" / f"minimax-call-{task_key}{suffix}.json"
            )
            canonical_path.parent.mkdir(parents=True, exist_ok=True)
            canonical_path.write_text(
                json.dumps(canonical, ensure_ascii=False, indent=2), encoding="utf-8"
            )

        log.event(
            "patch.apply",
            summary=f"落地 {len(applied_files)} 个文件",
            files=applied_files,
            diff_path=str(diff_path),
        )
        payload = {
            "record": str(path),
            "model": (final_record or {}).get("model"),
            "changed_files": applied_files,
            "rounds": rounds,
            "diff_path": str(diff_path),
        }
        _dump(payload)
        if args.verify_cmd and rounds[-1].get("verify_exit_code") != 0:
            print("错误：最后一轮验证未通过；补丁、diff 与验证记录已保留", file=sys.stderr)
            return EXIT_ERROR
        return EXIT_OK
    except (SeekdbUnavailable, MiniMaxError, PowerContextError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_ERROR
    finally:
        log.close()


def cmd_apply(args: argparse.Namespace) -> int:
    log = EvidenceLog()
    try:
        payload = _read_json(args.response)
        text = payload.get("response", {}).get("text") or payload.get("text") or ""
        if not text:
            print("错误：响应文件里没有可用的模型输出文本", file=sys.stderr)
            return EXIT_ERROR
        changes = extract_changes(text)
        if not changes:
            print("错误：未能从模型输出中解析出文件改动", file=sys.stderr)
            return EXIT_ERROR
        project_root = _project_root(args)
        result = apply_changes(project_root, changes, dry_run=args.dry_run)
        if not args.dry_run:
            _refresh_index(project_root, args.project, log)
        diff_path = Path(args.diff_out) if args.diff_out else (
            config.EVIDENCE_DIR / "diffs" / "applied.diff"
        )
        diff_path.parent.mkdir(parents=True, exist_ok=True)
        diff_path.write_text(combined_diff(result["applied"]), encoding="utf-8")
        log.event(
            "patch.apply",
            summary=f"落地 {len(result['applied'])} 个文件",
            files=[item["path"] for item in result["applied"]],
            diff_path=str(diff_path),
        )
        _dump(
            {
                "applied": [
                    {"path": item["path"], "created": item["created"], "diff": item["diff"]}
                    for item in result["applied"]
                ],
                "diff_path": str(diff_path),
            }
        )
        return EXIT_OK
    except (SeekdbUnavailable, OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_ERROR
    finally:
        log.close()


# --------------------------------------------------------------------- status
def cmd_status(args: argparse.Namespace) -> int:
    status: dict[str, Any] = {"module_version": config.MODULE_VERSION}
    try:
        with MaterialStore() as store:
            status["seekdb"] = {
                "available": True,
                "db_dir": str(config.SEEKDB_DIR),
                **store.stats(),
            }
    except SeekdbUnavailable as exc:
        status["seekdb"] = {"available": False, "error": str(exc)}

    try:
        client = MemoryClient()
        healthy = client.health()
        status["powercontext"] = {
            "available": healthy,
            "url": client.base_url,
            "scope_id": client.scope_id,
            "scope_title": client.scope_title,
        }
        if healthy:
            status["powercontext"]["states"] = len(client.list_states())
    except PowerContextError as exc:
        status["powercontext"] = {"available": False, "url": config.POWERCONTEXT_URL, "error": str(exc)}

    status["minimax"] = MiniMaxClient().describe()
    status["paths"] = {
        "home": str(config.HOME),
        "seekdb_dir": str(config.SEEKDB_DIR),
        "evidence_dir": str(config.EVIDENCE_DIR),
        "business_root": str(config.BUSINESS_ROOT),
    }
    _dump(status)
    return EXIT_OK


# ------------------------------------------------------------------------ sql
def cmd_sql(args: argparse.Namespace) -> int:
    statement = " ".join(args.statement.split())
    if not statement.upper().startswith(("SELECT", "WITH", "SHOW", "DESCRIBE", "EXPLAIN")):
        print("错误：sql 子命令只允许只读查询", file=sys.stderr)
        return EXIT_ERROR
    try:
        with MaterialStore() as store:
            rows = store._execute(statement)
            for row in rows:
                print("\t".join("" if value is None else str(value) for value in row))
            print(f"({len(rows)} 行)", file=sys.stderr)
        return EXIT_OK
    except (SeekdbUnavailable, Exception) as exc:  # noqa: BLE001 - 统一转成可读错误
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_ERROR


# ---------------------------------------------------------------------- reset
def cmd_reset(args: argparse.Namespace) -> int:
    if config.SEEKDB_DIR.exists():
        shutil.rmtree(config.SEEKDB_DIR)
    config.SEEKDB_DIR.mkdir(parents=True, exist_ok=True)
    if config.SCOPES_FILE.exists():
        config.SCOPES_FILE.unlink()
    print(f"已清空索引目录 {config.SEEKDB_DIR} 与 scope 缓存 {config.SCOPES_FILE}")
    return EXIT_OK


# ---------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sddctx", description="SDD 工程上下文模块（seekdb + PowerContext + MiniMax）"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(target: argparse.ArgumentParser) -> None:
        target.add_argument("--project", default=config.PROJECT_NAME, help="业务工程在索引中的项目名")
        target.add_argument(
            "--project-root", default=None, help="业务工程根目录（默认 minimax/business）"
        )

    p_import = sub.add_parser("import", help="导入业务工程资料到 seekdb")
    add_common(p_import)
    p_import.set_defaults(func=cmd_import)

    p_context = sub.add_parser("context", help="组装开发上下文")
    add_common(p_context)
    p_context.add_argument("--task", required=True, help="任务描述（自然语言）")
    p_context.add_argument("--task-id", default=None, help="任务编号")
    p_context.add_argument("--top-k", type=int, default=None, help="每类资料检索条数")
    p_context.add_argument("--extra", type=int, default=None, help="任务驱动的补充候选条数")
    p_context.add_argument("--format", choices=["json", "md"], default="json", help="标准输出格式")
    p_context.add_argument("--out", default=None, help="把 JSON 上下文写入指定文件")
    p_context.add_argument("--md-out", default=None, help="把 Markdown 上下文写入指定文件")
    p_context.add_argument("--require", default=None, help="必需来源清单 JSON（校验用）")
    p_context.add_argument("--no-state", action="store_true", help="不读取 PowerContext 任务状态")
    p_context.set_defaults(func=cmd_context)

    p_state = sub.add_parser("state", help="任务状态（PowerContext）")
    state_sub = p_state.add_subparsers(dest="state_command", required=True)
    p_save = state_sub.add_parser("save", help="写入任务状态")
    p_save.add_argument("--task-id", default=None)
    p_save.add_argument("--file", required=True, help="任务状态 JSON 文件")
    p_save.set_defaults(func=cmd_state_save)
    p_show = state_sub.add_parser("show", help="读取任务状态")
    p_show.add_argument("--task-id", required=True)
    p_show.set_defaults(func=cmd_state_show)
    p_list = state_sub.add_parser("list", help="列出任务状态")
    p_list.set_defaults(func=cmd_state_list)

    p_patch = sub.add_parser("patch", help="调用 MiniMax 生成补丁")
    add_common(p_patch)
    p_patch.add_argument("--task", required=True)
    p_patch.add_argument("--task-id", default=None)
    p_patch.add_argument("--top-k", type=int, default=None)
    p_patch.add_argument("--extra", type=int, default=None)
    p_patch.add_argument("--max-tokens", type=int, default=16000)
    p_patch.add_argument(
        "--verify-cmd",
        default=None,
        help="落地后执行的验证命令（在业务工程目录下执行）；未通过则把输出回灌给模型再改一轮",
    )
    p_patch.add_argument(
        "--max-rounds", type=int, default=3, help="最多允许几轮「生成→验证→修正」"
    )
    p_patch.add_argument(
        "--replay", default=None, help="回放一份已保存的 MiniMax 响应记录（JSON），不发起真实调用"
    )
    p_patch.add_argument("--apply", action="store_true", help="生成后直接落地")
    p_patch.add_argument("--dry-run", action="store_true", help="只解析不写盘")
    p_patch.add_argument("--diff-out", default=None)
    p_patch.add_argument("--no-state", action="store_true")
    p_patch.set_defaults(func=cmd_patch)

    p_apply = sub.add_parser("apply", help="落地已保存的模型响应")
    add_common(p_apply)
    p_apply.add_argument("--response", required=True, help="模型响应记录 JSON")
    p_apply.add_argument("--dry-run", action="store_true")
    p_apply.add_argument("--diff-out", default=None)
    p_apply.set_defaults(func=cmd_apply)

    p_status = sub.add_parser("status", help="查看三方状态")
    p_status.set_defaults(func=cmd_status)

    p_sql = sub.add_parser("sql", help="对索引执行只读查询")
    p_sql.add_argument("statement")
    p_sql.set_defaults(func=cmd_sql)

    p_reset = sub.add_parser("reset", help="清空索引与 scope 缓存")
    p_reset.set_defaults(func=cmd_reset)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:  # pragma: no cover
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
