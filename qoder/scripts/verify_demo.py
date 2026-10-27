"""End-to-end verification for RecallCoach.

Checks the real seekdb engine (vector + IK full-text hybrid retrieval) and the
real PowerContext HTTP service (memory write, recall, reuse), without any
external model API.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import coach  # noqa: E402
from app.config import SAMPLES_DIR, SEEKDB_DIR  # noqa: E402
from app.ingest import load_sample_files  # noqa: E402
from app.memory import MemoryClient, PowerContextError, parse_prepared  # noqa: E402
from app.seekdb_store import StudyStore  # noqa: E402

CHECKS: list[dict[str, object]] = []


def check(name: str, condition: bool, detail: object = None) -> bool:
    CHECKS.append({"check": name, "ok": bool(condition), "detail": detail})
    print(("[OK]   " if condition else "[FAIL] ") + name)
    if detail is not None:
        print("       " + json.dumps(detail, ensure_ascii=False)[:500])
    return bool(condition)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--learner", default="验收同学")
    parser.add_argument("--db", type=Path, default=SEEKDB_DIR)
    parser.add_argument("--fresh", action="store_true", help="重建知识集合（会清空已有知识块）")
    parser.add_argument("--days", type=int, default=5)
    parser.add_argument("--minutes", type=int, default=45)
    parser.add_argument("--report", type=Path, default=ROOT / "docs/verification-report.json")
    args = parser.parse_args()

    started = time.time()
    print(f"RecallCoach 验收 · 学习者={args.learner} · 数据库={args.db}")
    print("=" * 72)

    # 1. PowerContext service
    memory = MemoryClient()
    if not check("PowerContext 服务可访问", memory.health(), {"url": memory.base_url}):
        print("请先启动 PowerContext：bash scripts/dev.sh start（见 README）。")
        return 2
    scope_id = memory.ensure_scope(args.learner)
    check("创建/复用学习者 Scope", bool(scope_id), {"scope_id": scope_id})

    # 2. seekdb ingestion
    try:
        store = StudyStore(db_path=args.db)
    except Exception as exc:
        print(f"[FAIL] 无法打开 seekdb：{exc}")
        print("如果应用正在运行，请先停止应用，或使用 --db 指向另一个目录。")
        return 2
    if args.fresh:
        store.reset()
    imported = []
    for material in load_sample_files(SAMPLES_DIR):
        count = store.upsert_documents(
            str(material["course"]), str(material["source"]), material["chunks"]
        )
        imported.append({"course": material["course"], "chunks": count})
    stats = store.stats()
    check("示例资料写入 seekdb", stats["total_chunks"] >= 25, imported)
    check(
        "三门课程均已建立章节",
        len(stats["courses"]) == 3,
        [(item["course"], len(item["chapters"])) for item in stats["courses"]],
    )

    # 3. hybrid retrieval + citations
    query = "为什么 TCP 需要三次握手，两次不够吗？"
    retrieval = store.hybrid_search(query, n_results=5)
    top_course = retrieval["hits"][0]["metadata"].get("course") if retrieval["hits"] else ""
    top_chapter = retrieval["hits"][0]["metadata"].get("chapter") if retrieval["hits"] else ""
    check(
        "seekdb 混合检索命中相关内容",
        bool(retrieval["hits"]) and top_course == "计算机网络" and "三次握手" in top_chapter,
        {
            "mode": retrieval["mode"],
            "top": [
                (hit["metadata"].get("course"), hit["metadata"].get("chapter"))
                for hit in retrieval["hits"][:3]
            ],
        },
    )
    answer = coach.extractive_answer(query, retrieval["hits"])
    check(
        "回答包含检索证据与出处",
        "三次握手" in answer["answer"] and len(answer["citations"]) >= 1,
        {"citations": len(answer["citations"]), "answer": answer["answer"][:160]},
    )

    filtered = store.hybrid_search("死锁的四个必要条件", course="操作系统", n_results=3)
    check(
        "按课程过滤的混合检索生效",
        bool(filtered["hits"])
        and all(hit["metadata"].get("course") == "操作系统" for hit in filtered["hits"]),
        [(hit["metadata"].get("course"), hit["metadata"].get("chapter")) for hit in filtered["hits"]],
    )

    # 4. quiz generation
    chunks = store.all_chunks()
    questions = coach.make_quiz(chunks, count=5)
    courses = {question["course"] for question in questions}
    check(
        "根据资料生成自测题",
        len(questions) >= 3
        and all(question["prompt"] and question["answer"] and question["reference"] for question in questions)
        and len(courses) >= 2,
        [(question["course"], question["chapter"], question["answer"]) for question in questions],
    )

    # 5. memory writes (idempotent: skip texts that already exist)
    weak_text = coach.format_weak("操作系统", "死锁", "银行家算法", "不会")
    weak_text_2 = coach.format_weak("计算机网络", "TCP 三次握手", "为什么两次不够", "模糊")
    preference_text = coach.format_preference(args.minutes, args.days)
    existing_texts = {str(record.get("text") or "") for record in memory.list_memories(args.learner)}
    if weak_text not in existing_texts:
        memory.remember(args.learner, "weak_point", weak_text, reason="验收：标记薄弱点")
    if weak_text_2 not in existing_texts:
        memory.remember(args.learner, "weak_point", weak_text_2, reason="验收：标记薄弱点")
    if preference_text not in existing_texts:
        memory.remember(args.learner, "preference", preference_text, reason="验收：写入复习偏好")
    records = memory.list_memories(args.learner)
    texts = [str(record.get("text") or "") for record in records]
    check("PowerContext 保存薄弱点与偏好", weak_text in texts and len(texts) >= 3, texts[:5])

    parsed = coach.parse_memories(records)
    check(
        "记忆可被解析为学习画像",
        ("操作系统", "死锁") in parsed["weak_topics"]
        and parsed["preferences"].get("minutes") == args.minutes
        and parsed["preferences"].get("days") == args.days,
        {
            "weak": parsed["weak"][:3],
            "preferences": parsed["preferences"],
        },
    )

    # 6. prepared context recall
    context = memory.prepare(args.learner, "死锁 薄弱点 复习计划", max_bytes=4000)
    items = parse_prepared(context.get("content") or "")
    check(
        "PowerContext 召回记忆上下文",
        context.get("status") == "ready" and any("死锁" in item for item in items),
        {"status": context.get("status"), "items": items[:3]},
    )

    # 7. memory-aware quiz
    weak_quiz = coach.make_quiz(chunks, count=5, weak_topics=parsed["weak_topics"])
    check(
        "薄弱点记忆影响出题顺序",
        any(question["weak"] for question in weak_quiz),
        [(question["course"], question["chapter"], question["weak"]) for question in weak_quiz],
    )

    # 8. plan uses memory
    plan = coach.build_plan(stats["courses"], parsed, args.days, args.minutes)
    first_day = plan["days"][0]["items"] if plan["days"] else []
    first_titles = [f"{item['course']}·{item['chapter']}" for item in first_day]
    check(
        "复习计划优先安排薄弱点",
        len(plan["days"]) == args.days and "操作系统·死锁" in first_titles,
        {"first_day": first_titles, "summary": plan["summary"]},
    )

    elapsed = time.time() - started
    passed = sum(1 for item in CHECKS if item["ok"])
    report = {
        "generated_at": date.today().isoformat(),
        "learner": args.learner,
        "scope_id": scope_id,
        "seekdb": {
            "path": str(args.db),
            "collection": "study_chunks",
            "embedder": getattr(store.embedder, "mode", "unknown"),
            "total_chunks": stats["total_chunks"],
            "courses": stats["courses"],
        },
        "powercontext": {"url": memory.base_url, "scope_id": scope_id},
        "checks": CHECKS,
        "passed": passed,
        "total": len(CHECKS),
        "elapsed_seconds": round(elapsed, 2),
        "external_model_calls": 0,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=" * 72)
    print(f"结果：{passed}/{len(CHECKS)} 项通过，用时 {elapsed:.1f}s")
    print(f"报告：{args.report}")
    return 0 if passed == len(CHECKS) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except PowerContextError as exc:
        print(f"[FAIL] PowerContext 调用失败：{exc}")
        raise SystemExit(2)
    except Exception:
        traceback.print_exc()
        raise SystemExit(3)
