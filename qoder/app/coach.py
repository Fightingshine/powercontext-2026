"""Rule-based coach logic: extractive answers, quizzes and review planning."""

from __future__ import annotations

import math
import random
import re
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

_RE_EN = re.compile(r"[A-Za-z][A-Za-z0-9_+\-.]{1,24}")
_RE_CJK = re.compile(r"[\u4e00-\u9fff]")
_RE_SENTENCE = re.compile(r"(?<=[。！？；!?;\n])")
_RE_DEF = re.compile(
    r"([\u4e00-\u9fa5A-Za-z][\u4e00-\u9fa5A-Za-z0-9+\-.]{1,16}?)(?:是指|指的是|定义为|称为|叫做|是|指)"
)
_RE_QUOTED = re.compile(r"[「“《]([^」”》]{2,24})[」”》]")
_RE_ACRONYM = re.compile(r"\b[A-Z][A-Z0-9]{1,7}\b")
_RE_TAG = re.compile(r"^【[^】]{1,40}】")
_STOP = set("的了和是在与及或对把被让为这那有也就都而很等一个我们你们他们它们其中所以如果因为")
_GENERIC = {"全文", "总结", "本章", "重点", "概念", "内容", "问题", "方法", "示例", "注意"}
_BAD_PREFIX = (
    "需要", "注意", "常见", "主要", "重要", "基本", "如果", "因为", "所以", "因此",
    "其中", "我们", "它们", "这可", "通常", "一般", "实际", "例如",
)


def _sentences(text: str) -> list[str]:
    text = _RE_TAG.sub("", text.strip())
    parts = [_RE_TAG.sub("", part.strip(" \n\t")) for part in _RE_SENTENCE.split(text)]
    return [part for part in parts if len(part) >= 8]


def _chapter_terms(chapter: str) -> list[str]:
    parts = re.split(r"[\s、，,（）()与和/]+", chapter or "")
    return [part for part in parts if 2 <= len(part) <= 16 and part != "全文"]


def _clean_term(term: str) -> str:
    term = term.strip(" 　·:：，。；;、（）()「」“”《》")
    for prefix in _BAD_PREFIX:
        if term.startswith(prefix):
            return ""
    while term and term[-1] in "的是指为和与及或在里等":
        term = term[:-1]
    if not (2 <= len(term) <= 16):
        return ""
    if term in _GENERIC or all(char in _STOP for char in term):
        return ""
    if "的" in term or "了" in term:
        return ""
    return term


def _tokens(text: str) -> list[str]:
    tokens = [word.lower() for word in _RE_EN.findall(text)]
    cjk = "".join(_RE_CJK.findall(text))
    for size in (2, 3):
        for index in range(len(cjk) - size + 1):
            gram = cjk[index : index + size]
            if not all(char in _STOP for char in gram):
                tokens.append(gram)
    return tokens


def _score_sentence(sentence: str, query_tokens: set[str], query: str = "") -> float:
    if not query_tokens:
        return 0.0
    tokens = _tokens(sentence)
    if not tokens:
        return 0.0
    overlap = sum(1 for token in tokens if token in query_tokens)
    score = overlap / math.sqrt(len(tokens))
    if re.search(r"是指|指的是|定义为|称为|叫做", sentence):
        score += 0.18
    elif re.search(r"是|指|包括|分为", sentence):
        score += 0.04
    if re.search(r"为什么|原因|目的", query) and re.search(
        r"因为|原因|目的|解决|避免|防止", sentence
    ):
        score += 0.1
    return score


def extractive_answer(query: str, hits: list[dict[str, Any]]) -> dict[str, Any]:
    query_tokens = set(_tokens(query))
    ranked: list[tuple[float, str, int]] = []
    used: set[str] = set()
    for hit_index, hit in enumerate(hits[:6], start=1):
        for position, sentence in enumerate(_sentences(hit.get("text", ""))[:12]):
            normalized = re.sub(r"\s+", "", sentence)
            if normalized in used:
                continue
            score = _score_sentence(sentence, query_tokens, query) - position * 0.004
            if score <= 0.02:
                continue
            used.add(normalized)
            ranked.append((score, sentence, hit_index))
    ranked.sort(key=lambda item: item[0], reverse=True)

    chosen: list[tuple[str, int]] = []
    per_hit: dict[int, int] = defaultdict(int)
    for _, sentence, hit_index in ranked:
        if len(chosen) >= 3:
            break
        if per_hit[hit_index] >= 2:
            continue
        per_hit[hit_index] += 1
        chosen.append((sentence, hit_index))

    if not chosen and hits:
        first = _sentences(hits[0].get("text", ""))[:2] or [hits[0].get("text", "")[:160]]
        chosen = [(sentence, 1) for sentence in first]

    definitional = [
        pair for pair in chosen if re.search(r"是指|指的是|定义为|称为|叫做", pair[0])
    ]
    if definitional:
        chosen = definitional + [pair for pair in chosen if pair not in definitional]

    citations = []
    for index, hit in enumerate(hits, start=1):
        metadata = hit.get("metadata") or {}
        citations.append(
            {
                "index": index,
                "course": metadata.get("course", ""),
                "chapter": metadata.get("chapter", ""),
                "source": metadata.get("source", ""),
                "chunk_id": hit.get("id", ""),
                "distance": hit.get("distance"),
                "snippet": _shorten(hit.get("text", ""), 220),
            }
        )

    if chosen:
        body = "".join(f"{sentence.rstrip()}[{index}] " for sentence, index in chosen).strip()
        lead = "根据你导入的资料（seekdb 向量 + 全文混合检索），可以这样理解：\n"
        answer = lead + body
    else:
        answer = "资料库里暂时没有检索到相关内容。换一种问法，或先把对应章节导入资料库。"

    return {
        "answer": answer,
        "citations": citations,
        "used_chunk_ids": sorted(
            {hits[hit_index - 1].get("id") for _, hit_index in chosen if 0 < hit_index <= len(hits)}
        ),
    }


def _shorten(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def extract_terms(text: str) -> list[str]:
    terms: list[str] = []

    def add(term: str) -> None:
        term = _clean_term(term)
        if term and term not in terms:
            terms.append(term)

    for match in _RE_DEF.findall(text):
        add(match)
    for match in _RE_QUOTED.findall(text):
        add(match)
    for match in _RE_ACRONYM.findall(text):
        add(match)
    return terms


def _definition_sentence(chunk_text: str, term: str) -> str | None:
    for sentence in _sentences(chunk_text):
        if term in sentence and 18 <= len(sentence) <= 190:
            return sentence
    for sentence in _sentences(chunk_text):
        if term in sentence:
            return sentence
    return None


def _pick_term(chunk_text: str, chapter: str, seen: set[str]) -> tuple[str, str] | None:
    chapter_candidates = [
        term for term in sorted(_chapter_terms(chapter), key=len, reverse=True) if term not in seen
    ]
    candidates = chapter_candidates + [
        term for term in extract_terms(chunk_text) if term not in seen and term not in chapter_candidates
    ]
    for term in candidates:
        sentence = _definition_sentence(chunk_text, term)
        if not sentence:
            continue
        if re.fullmatch(r"[A-Z][A-Z0-9]{1,7}", term):
            phrase = re.search(re.escape(term) + r"\s+([A-Za-z][A-Za-z\-]{2,20})", sentence)
            if phrase:
                candidate = f"{term} {phrase.group(1)}"
                if candidate in sentence and candidate not in seen:
                    return candidate, sentence
        return term, sentence
    return None


def make_quiz(
    chunks: list[dict[str, Any]],
    count: int = 5,
    weak_topics: set[tuple[str, str]] | None = None,
    seed: int | None = None,
) -> list[dict[str, Any]]:
    weak_topics = weak_topics or set()
    if not chunks:
        return []
    rng = random.Random(seed)
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for chunk in chunks:
        metadata = chunk.get("metadata") or {}
        key = (str(metadata.get("course", "")), str(metadata.get("chapter", "")))
        grouped[key].append(chunk)

    keys = list(grouped)
    weak_keys = sorted(key for key in keys if key in weak_topics)
    other_keys = sorted(
        (key for key in keys if key not in weak_topics),
        key=lambda key: (-len(grouped[key]), key),
    )
    if len(other_keys) > 2:
        head = other_keys[: max(2, len(other_keys) // 2)]
        rng.shuffle(head)
        other_keys = head + other_keys[len(head) :]
    keys = weak_keys + other_keys

    ordered: list[dict[str, Any]] = []
    scheduled: set[str] = set()
    for key in weak_keys:
        for chunk in grouped[key][:4]:
            chunk_id = str(chunk.get("id", ""))
            if chunk_id not in scheduled:
                scheduled.add(chunk_id)
                ordered.append(chunk)
    offsets: dict[tuple[str, str], int] = defaultdict(int)
    while len(ordered) < len(chunks):
        progressed = False
        for key in keys:
            index = offsets[key]
            if index < len(grouped[key]):
                chunk = grouped[key][index]
                offsets[key] += 1
                chunk_id = str(chunk.get("id", ""))
                if chunk_id not in scheduled:
                    scheduled.add(chunk_id)
                    ordered.append(chunk)
                progressed = True
        if not progressed:
            break

    questions: list[dict[str, Any]] = []
    seen_terms: set[str] = set()
    per_key: dict[tuple[str, str], int] = defaultdict(int)
    for chunk in ordered:
        if len(questions) >= count:
            break
        metadata = chunk.get("metadata") or {}
        key = (str(metadata.get("course", "")), str(metadata.get("chapter", "")))
        if per_key[key] >= 2:
            continue
        picked = _pick_term(chunk.get("text", ""), key[1], seen_terms)
        if picked is None:
            sentences = _sentences(chunk.get("text", ""))
            if not sentences:
                continue
            term = key[1] if key[1] and key[1] != "全文" else _shorten(sentences[0], 12)
            if term in seen_terms:
                continue
            sentence = sentences[0]
        else:
            term, sentence = picked
        seen_terms.add(term)
        per_key[key] += 1

        use_fill = len(questions) % 3 != 2 and sentence.count(term) <= 2
        reference = _shorten(sentence, 220)
        if use_fill:
            prompt = (
                f"补全知识点（{key[0]} · {key[1]}）：\n"
                + sentence.replace(term, "____", 1)
            )
            qtype = "fill"
        else:
            prompt = f"合上笔记，用自己的话解释：{term}（{key[0]} · {key[1]}）"
            qtype = "recall"
        questions.append(
            {
                "id": f"q{len(questions) + 1}",
                "type": qtype,
                "course": key[0],
                "chapter": key[1],
                "source": metadata.get("source", ""),
                "chunk_id": chunk.get("id", ""),
                "prompt": prompt,
                "answer": term,
                "reference": reference,
                "weak": key in weak_topics,
            }
        )
    return questions


def _dedupe(items: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[tuple[str, str, str]] = set()
    output: list[dict[str, str]] = []
    for item in items:
        key = (item["course"], item["chapter"], item.get("detail", ""))
        if key in seen:
            continue
        seen.add(key)
        output.append(item)
    return output


def parse_memories(records: list[dict[str, Any]]) -> dict[str, Any]:
    weak: list[dict[str, str]] = []
    mastered: list[dict[str, str]] = []
    preferences: dict[str, Any] = {}
    for record in records:
        text = str(record.get("text") or "")
        kind = str(record.get("kind") or "")
        parts = text.split("｜")
        if kind == "weak_point" or text.startswith("薄弱点｜"):
            if len(parts) >= 4:
                item = {"course": parts[1], "chapter": parts[2], "detail": parts[3]}
                if len(parts) >= 5:
                    item["rating"] = parts[4]
                weak.append(item)
        elif kind == "mastered" or text.startswith("已掌握｜"):
            if len(parts) >= 4:
                mastered.append({"course": parts[1], "chapter": parts[2], "detail": parts[3]})
        elif kind == "preference" or text.startswith("偏好｜"):
            match_minutes = re.search(r"每日(\d+)分钟", text)
            match_days = re.search(r"冲刺(\d+)天", text)
            if match_minutes:
                preferences["minutes"] = int(match_minutes.group(1))
            if match_days:
                preferences["days"] = int(match_days.group(1))
    weak = _dedupe(weak)
    mastered = _dedupe(mastered)
    return {
        "weak": weak,
        "mastered": mastered,
        "preferences": preferences,
        "weak_topics": {(item["course"], item["chapter"]) for item in weak},
        "mastered_topics": {(item["course"], item["chapter"]) for item in mastered},
    }


def weak_hint(parsed: dict[str, Any], limit: int = 4) -> str:
    return " ".join(
        f"{item['course']} {item['chapter']} {item['detail']}"
        for item in parsed["weak"][:limit]
    )

def weak_topic_set(records: list[dict[str, Any]]) -> set[tuple[str, str]]:
    return parse_memories(records)["weak_topics"]


def build_plan(
    course_stats: list[dict[str, Any]],
    memory: dict[str, Any],
    days: int,
    minutes: int,
    start: date | None = None,
) -> dict[str, Any]:
    start = start or date.today()
    days = max(1, min(int(days), 30))
    minutes = max(15, min(int(minutes), 240))
    weak_topics: set[tuple[str, str]] = memory.get("weak_topics") or set()
    mastered_topics: set[tuple[str, str]] = memory.get("mastered_topics") or set()

    topics: list[dict[str, Any]] = []
    for course in course_stats:
        course_name = str(course.get("course") or "")
        for chapter in course.get("chapters") or []:
            key = (course_name, str(chapter))
            topics.append(
                {
                    "course": course_name,
                    "chapter": str(chapter),
                    "weak": key in weak_topics,
                    "mastered": key in mastered_topics,
                }
            )
    topics.sort(key=lambda item: (0 if item["weak"] else 1, 1 if item["mastered"] else 0, item["course"], item["chapter"]))

    if not topics:
        return {
            "days": [],
            "summary": "资料库还是空的，先导入课程资料（或点击“载入示例资料”），我才能排出复习顺序。",
            "priorities": [],
        }

    capacity = max(1, min(3, (minutes + 29) // 30))
    schedules: list[dict[str, Any]] = []
    cursor = 0
    for offset in range(days):
        current = start + timedelta(days=offset)
        items: list[dict[str, Any]] = []
        for _ in range(capacity):
            topic = topics[cursor % len(topics)]
            cursor += 1
            item_minutes = max(15, minutes // capacity)
            actions = ["回看笔记与例题", "限时自测 3 题", "口述复述核心概念"]
            if topic["weak"]:
                actions.insert(0, "先补薄弱点，再做 2 道同类题")
            items.append(
                {
                    "course": topic["course"],
                    "chapter": topic["chapter"],
                    "minutes": item_minutes,
                    "weak": topic["weak"],
                    "mastered": topic["mastered"],
                    "actions": actions,
                }
            )
        theme = "薄弱点优先" if any(item["weak"] for item in items) else "稳步推进"
        schedules.append(
            {
                "date": current.isoformat(),
                "weekday": "周" + "一二三四五六日"[current.weekday()],
                "theme": theme,
                "items": items,
            }
        )

    weak_count = len([topic for topic in topics if topic["weak"]])
    summary = (
        f"共 {len(topics)} 个章节，其中 {weak_count} 个来自你的薄弱点记忆；"
        f"按每天 {minutes} 分钟、{capacity} 个章节安排 {days} 天。"
    )
    return {
        "days": schedules,
        "summary": summary,
        "priorities": topics[: min(6, len(topics))],
        "capacity": capacity,
    }


def format_weak(course: str, chapter: str, detail: str, rating: str) -> str:
    return f"薄弱点｜{course}｜{chapter}｜{detail}｜{rating}"


def format_mastered(course: str, chapter: str, detail: str) -> str:
    return f"已掌握｜{course}｜{chapter}｜{detail}"


def format_preference(minutes: int, days: int) -> str:
    return f"偏好｜每日{minutes}分钟｜冲刺{days}天"


def format_progress(course: str, mastered: int, fuzzy: int, forgot: int, total: int) -> str:
    return (
        f"进度｜{date.today().isoformat()}｜{course}｜测{total}题｜"
        f"掌握{mastered}/模糊{fuzzy}/不会{forgot}"
    )
