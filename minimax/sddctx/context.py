"""开发上下文组装：把规格、代码、测试和任务状态拼成一份可执行上下文。

组装流程（每一步都对应 seekdb 或 PowerContext 的一次真实调用）：

1. 用任务描述在 seekdb 中做混合检索，取回适用的**规格条目**；
2. 按规格里声明的 ``相关符号`` / ``相关测试`` 回查索引，定位**需要修改的代码**
   和**用于验证的测试**（同时补齐整份文件，避免只看片段）；
3. 再用任务描述检索一次代码与测试，把规格没覆盖但同样相关的条目作为补充候选；
4. 从 PowerContext 读回**任务状态**（已完成、待办、已有验证结果），
   并调用 ``/v1/context/prepare`` 取得可复用的历史上下文。

输出既能给人看（Markdown），也能被程序消费（JSON），并且每条来源都带
文件路径、行号与命中方式，便于逐条核对。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config
from .memory import MemoryClient, PowerContextError
from .store import MaterialStore
from .validation import source_errors


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _filter_by_score(hits: list[dict[str, Any]], top_k: int, ratio: float) -> list[dict[str, Any]]:
    """按全文得分比例做相关性筛选。

    检索由 seekdb 完成，这里只是把"最相关的一条"当作基准，砍掉得分明显偏低的条目，
    避免把不相关的规格、代码和测试塞进上下文。全文没有任何命中时退回按向量顺序取。
    """
    if not hits:
        return []
    scored = [hit for hit in hits if hit.get("fulltext_score") is not None]
    if not scored:
        return hits[:top_k]
    threshold = max(float(hit["fulltext_score"]) for hit in scored) * ratio
    kept = [hit for hit in hits if float(hit.get("fulltext_score") or 0.0) >= threshold]
    return kept[:top_k]


def _module_name(path: str) -> str:
    """从 ``src/pkg/module.py`` 取出模块名 ``module``。"""
    stem = Path(path).stem
    return stem


def _regression_test_patterns(code_paths: list[str]) -> list[str]:
    """按命名约定推导回归测试文件通配符。

    ``src/orderhub/repository.py`` 对应 ``tests/test_repository_*.py``。
    """
    patterns = []
    for path in code_paths:
        stem = _module_name(path)
        patterns.append(f"%test_{stem}_%")
    return patterns


def _spec_title(content: str, fallback: str) -> str:
    for line in content.splitlines():
        if line.startswith("## "):
            parts = line[3:].split(" ", 1)
            return parts[1].strip() if len(parts) > 1 else fallback
    return fallback


def _spec_rule(content: str) -> str:
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("- 规则：") or stripped.startswith("- 规则:"):
            return stripped.split("：", 1)[-1].split(":", 1)[-1].strip()
    return ""


def build_context(
    task_text: str,
    task_id: str | None = None,
    project: str | None = None,
    store: MaterialStore | None = None,
    memory: MemoryClient | None = None,
    top_k: int | None = None,
    extra_candidates: int | None = None,
    use_state: bool = True,
    project_root: Path | None = None,
) -> dict[str, Any]:
    """组装一次开发任务的上下文。"""
    project = project or config.PROJECT_NAME
    top_k = top_k or config.DEFAULT_TOP_K
    extra_candidates = (
        config.DEFAULT_EXTRA_CANDIDATES if extra_candidates is None else extra_candidates
    )

    own_store = store is None
    store = store or MaterialStore()
    own_memory = memory is None
    memory = memory or MemoryClient()

    db_queries: list[str] = []

    # 1) 规格检索 ---------------------------------------------------------
    spec_hits = _filter_by_score(
        store.search(project, "spec", task_text, top_k=max(top_k * 3, top_k)),
        top_k,
        config.SPEC_SCORE_RATIO,
    )
    specs: list[dict[str, Any]] = []
    for hit in spec_hits:
        specs.append(
            {
                "spec_id": hit["spec_id"],
                "title": _spec_title(hit["content"], hit["spec_id"]),
                "rule": _spec_rule(hit["content"]),
                "path": hit["path"],
                "content": hit["content"],
                "related_symbols": hit["related_symbols"],
                "related_tests": hit["related_tests"],
                "fulltext_rank": hit.get("fulltext_rank"),
                "fulltext_score": hit.get("fulltext_score"),
                "vector_rank": hit.get("vector_rank"),
                "vector_distance": hit.get("vector_distance"),
                "rrf_score": hit.get("rrf_score"),
                "selected_by": "seekdb 混合检索（全文 IK + 向量 HNSW，RRF 合并）",
            }
        )

    # 2) 由规格声明回查代码与测试 ---------------------------------------
    required_symbols: list[str] = []
    required_tests: list[str] = []
    for spec in specs:
        for symbol in spec["related_symbols"]:
            if symbol not in required_symbols:
                required_symbols.append(symbol)
        for test_path in spec["related_tests"]:
            if test_path not in required_tests:
                required_tests.append(test_path)

    # 2b) 同一符号的其他规格：SDD 里"要改某个符号，就得遵守所有约束它的规格"，
    #     因此把约束了相同符号的规格一并纳入，避免漏掉措辞不同但同样适用的条目。
    known_spec_ids = {spec["spec_id"] for spec in specs}
    for hit in store.fetch_specs_by_symbol(project, required_symbols):
        if hit["spec_id"] in known_spec_ids:
            continue
        known_spec_ids.add(hit["spec_id"])
        specs.append(
            {
                "spec_id": hit["spec_id"],
                "title": _spec_title(hit["content"], hit["spec_id"]),
                "rule": _spec_rule(hit["content"]),
                "path": hit["path"],
                "content": hit["content"],
                "related_symbols": hit["related_symbols"],
                "related_tests": hit["related_tests"],
                "fulltext_rank": hit.get("fulltext_rank"),
                "fulltext_score": hit.get("fulltext_score"),
                "vector_rank": None,
                "vector_distance": None,
                "rrf_score": None,
                "selected_by": "约束同一符号的其他规格（seekdb 按『相关符号』精确查询）",
            }
        )
        for symbol in hit["related_symbols"]:
            if symbol not in required_symbols:
                required_symbols.append(symbol)
        for test_path in hit["related_tests"]:
            if test_path not in required_tests:
                required_tests.append(test_path)

    code_items: list[dict[str, Any]] = []
    test_items: list[dict[str, Any]] = []
    seen_code: set[tuple[str, str]] = set()
    seen_test: set[tuple[str, str]] = set()

    symbol_hits = store.fetch_by_symbols(project, "code", required_symbols)
    for hit in symbol_hits:
        key = (hit["path"], hit["symbol"])
        if key in seen_code:
            continue
        seen_code.add(key)
        code_items.append(
            {
                "symbol": hit["symbol"],
                "path": hit["path"],
                "start_line": hit["start_line"],
                "end_line": hit["end_line"],
                "content": hit["content"],
                "selected_by": "规格条目声明的『相关符号』",
            }
        )

    code_paths = sorted({item["path"] for item in code_items})
    for hit in store.fetch_by_paths(project, "code", code_paths):
        key = (hit["path"], hit["symbol"])
        if key in seen_code:
            continue
        seen_code.add(key)
        code_items.append(
            {
                "symbol": hit["symbol"],
                "path": hit["path"],
                "start_line": hit["start_line"],
                "end_line": hit["end_line"],
                "content": hit["content"],
                "selected_by": "同文件其余定义（补齐上下文）",
            }
        )

    for hit in store.fetch_by_paths(project, "test", required_tests):
        key = (hit["path"], hit["symbol"])
        if key in seen_test:
            continue
        seen_test.add(key)
        test_items.append(
            {
                "symbol": hit["symbol"],
                "path": hit["path"],
                "start_line": hit["start_line"],
                "end_line": hit["end_line"],
                "content": hit["content"],
                "selected_by": "规格条目声明的『相关测试』",
            }
        )

    # 3) 待修改代码文件对应的回归测试（按命名约定补齐）--------------------
    for pattern in _regression_test_patterns(sorted({item["path"] for item in code_items})):
        for hit in store.fetch_by_path_pattern(project, "test", pattern):
            key = (hit["path"], hit["symbol"])
            if key in seen_test:
                continue
            seen_test.add(key)
            test_items.append(
                {
                    "symbol": hit["symbol"],
                    "path": hit["path"],
                    "start_line": hit["start_line"],
                    "end_line": hit["end_line"],
                    "content": hit["content"],
                    "selected_by": "待修改代码文件的回归测试（按命名约定补齐）",
                }
            )

    # 4) 任务驱动的补充候选 ------------------------------------------------
    for hit in _filter_by_score(
        store.search(project, "code", task_text, top_k=max(extra_candidates * 3, extra_candidates)),
        extra_candidates,
        config.CANDIDATE_SCORE_RATIO,
    ):
        key = (hit["path"], hit["symbol"])
        if key in seen_code:
            continue
        seen_code.add(key)
        code_items.append(
            {
                "symbol": hit["symbol"],
                "path": hit["path"],
                "start_line": hit["start_line"],
                "end_line": hit["end_line"],
                "content": hit["content"],
                "selected_by": "任务描述直接检索的补充候选",
                "rrf_score": hit.get("rrf_score"),
                "fulltext_score": hit.get("fulltext_score"),
            }
        )
    for hit in _filter_by_score(
        store.search(project, "test", task_text, top_k=max(extra_candidates * 3, extra_candidates)),
        extra_candidates,
        config.CANDIDATE_SCORE_RATIO,
    ):
        key = (hit["path"], hit["symbol"])
        if key in seen_test:
            continue
        seen_test.add(key)
        test_items.append(
            {
                "symbol": hit["symbol"],
                "path": hit["path"],
                "start_line": hit["start_line"],
                "end_line": hit["end_line"],
                "content": hit["content"],
                "selected_by": "任务描述直接检索的补充候选",
                "rrf_score": hit.get("rrf_score"),
                "fulltext_score": hit.get("fulltext_score"),
            }
        )

    # 4) 任务状态与可复用上下文 -------------------------------------------
    state: dict[str, Any] | None = None
    prepared: dict[str, Any] | None = None
    state_error: str | None = None
    if use_state:
        try:
            if task_id:
                state = memory.get_state(task_id)
            if state is None and task_id:
                state = None
            prepared = memory.prepare(task_text or (task_id or "SDD 任务上下文"), max_bytes=4000)
        except PowerContextError as exc:
            state_error = str(exc)

    db_queries = list(store.statements)

    context = {
        "module_version": config.MODULE_VERSION,
        "generated_at": _now(),
        "task": {"id": task_id, "text": task_text},
        "project": project,
        "specs": specs,
        "code": code_items,
        "tests": test_items,
        "state": state,
        "prepared_context": prepared,
        "state_error": state_error,
        "db": {
            "engine": "seekdb (pylibseekdb)",
            "statements": db_queries,
            "statement_count": len(db_queries),
        },
        "counts": {
            "specs": len(specs),
            "code": len(code_items),
            "tests": len(test_items),
        },
    }
    if own_store:
        store.close()
    errors = source_errors(context, project_root or config.BUSINESS_ROOT)
    if errors:
        raise ValueError("索引来源已过时或不存在，请重新运行 import：" + "；".join(errors))
    context["markdown"] = render_markdown(context)
    if own_memory:
        pass
    return context


def check_required(context: dict[str, Any], required: dict[str, Any]) -> list[str]:
    """校验上下文中是否包含样例要求的来源，返回缺失项列表。"""
    missing: list[str] = []
    spec_ids = {item["spec_id"] for item in context["specs"]}
    for spec_id in required.get("spec_ids") or []:
        if spec_id not in spec_ids:
            missing.append(f"规格 {spec_id}")
    symbols = {item["symbol"] for item in context["code"]}
    for symbol in required.get("symbols") or []:
        if symbol not in symbols:
            missing.append(f"代码符号 {symbol}")
    test_paths = {item["path"] for item in context["tests"]}
    for path in required.get("test_paths") or []:
        if path not in test_paths:
            missing.append(f"测试文件 {path}")
    for marker in required.get("content_markers") or []:
        haystack = "\n".join(item["content"] for item in context["specs"])
        if marker not in haystack:
            missing.append(f"规格内容片段『{marker}』")
    return missing


def render_markdown(context: dict[str, Any]) -> str:
    """把上下文渲染成给开发助手看的 Markdown。"""
    lines: list[str] = []
    task = context["task"]
    lines.append("# 开发任务上下文")
    lines.append("")
    lines.append(f"- 任务编号：{task.get('id') or '（未指定）'}")
    lines.append(f"- 任务描述：{task.get('text')}")
    lines.append(f"- 业务工程：{context['project']}")
    lines.append(f"- 生成时间：{context['generated_at']}")
    lines.append("")

    lines.append("## 一、适用的规格条目")
    lines.append("")
    if context["specs"]:
        for spec in context["specs"]:
            lines.append(f"### {spec['spec_id']} {spec['title']}")
            lines.append(f"- 来源：`{spec['path']}`")
            lines.append(f"- 规则：{spec['rule']}")
            if spec["related_symbols"]:
                lines.append(f"- 相关符号：{', '.join(spec['related_symbols'])}")
            if spec["related_tests"]:
                lines.append(f"- 相关测试：{', '.join(spec['related_tests'])}")
            lines.append("")
    else:
        lines.append("（未检索到规格条目）")
        lines.append("")

    lines.append("## 二、需要修改的代码")
    lines.append("")
    if context["code"]:
        for item in context["code"]:
            lines.append(
                f"### `{item['path']}` 第 {item['start_line']}-{item['end_line']} 行"
                f" —— {item['symbol'] or '(模块)'}"
            )
            lines.append(f"- 选中方式：{item['selected_by']}")
            lines.append("")
            lines.append("```python")
            lines.append(item["content"])
            lines.append("```")
            lines.append("")
    else:
        lines.append("（未检索到代码）")
        lines.append("")

    lines.append("## 三、用于验证的测试")
    lines.append("")
    if context["tests"]:
        for item in context["tests"]:
            lines.append(
                f"### `{item['path']}` 第 {item['start_line']}-{item['end_line']} 行"
                f" —— {item['symbol'] or '(模块)'}"
            )
            lines.append(f"- 选中方式：{item['selected_by']}")
            lines.append("")
            lines.append("```python")
            lines.append(item["content"])
            lines.append("```")
            lines.append("")
    else:
        lines.append("（未检索到测试）")
        lines.append("")

    lines.append("## 四、任务状态（来自 PowerContext）")
    lines.append("")
    state = context.get("state")
    if state:
        lines.append(f"- 任务编号：{state.get('task_id')}")
        lines.append(f"- 标题：{state.get('title')}")
        done = state.get("done") or []
        todo = state.get("todo") or []
        lines.append(f"- 已完成事项：{'；'.join(done) if done else '（无）'}")
        lines.append(f"- 待办事项：{'；'.join(todo) if todo else '（无）'}")
        validation = state.get("validation") or []
        if validation:
            lines.append("- 已有验证结果：")
            for item in validation:
                lines.append(
                    f"  - `{item.get('command')}` → 退出码 {item.get('exit_code')}（{item.get('result')}）"
                )
        else:
            lines.append("- 已有验证结果：（无）")
    elif context.get("state_error"):
        lines.append(f"- 暂不可用：{context['state_error']}")
    else:
        lines.append("- 暂无该任务的状态记录。")
    lines.append("")

    prepared = context.get("prepared_context")
    if prepared and prepared.get("items"):
        lines.append("## 五、PowerContext 准备的历史上下文")
        lines.append("")
        for item in prepared["items"]:
            content = str(item.get("content") or "").strip()
            if content:
                lines.append(f"- {content}")
        lines.append("")

    lines.append("## 六、执行要求")
    lines.append("")
    lines.append("1. 只修改上面第二节列出的代码文件，不要改动测试文件。")
    lines.append("2. 修改必须满足第一节的每一条规格规则。")
    lines.append("3. 输出使用 `<<<FILE: 相对路径>>>` 包裹的完整文件内容。")
    lines.append("4. 不确定的地方不要猜，先说明需要确认什么。")
    return "\n".join(lines)
