"""Deterministic game rules. Only discovered facts cross the model boundary."""

from copy import deepcopy


def fresh_state(case):
    return {"case_id": case["id"], "loop": 1, "remaining": case["minutes"], "room": "hall", "known": [],
            "visited": ["hall"], "status": "playing", "actions": 0, "generation": 1}


def transition(case, original, action, target=""):
    state = deepcopy(original)
    catalog = {e["id"]: e for e in case["evidence"]}
    if action == "restart":
        state = fresh_state(case)
        state["generation"] = original["generation"] + 1
        return state, "新的调查档案已建立。旧回合仍保留在审计记录中。\n" + case["opening"]
    if action in {"look", "notes", "map", "help"}:
        messages = {"look": case["opening"] if state["actions"] == 0 else "你查看了当前现场和调查进度。",
                    "notes": "以下笔记均来自你亲自发现的记录。回溯不会抹去它们。",
                    "map": "可前往门厅、展厅、档案室和机房，区域间可直接移动，每次消耗1分钟；档案室需要先询问林岚取得口令。",
                    "help": "输入一条行动：前往 展厅／档案室／机房／门厅；调查 展柜／监控／值班表／调拨单／供电日志；询问 林岚／苏青／周航；笔记；地图；提示；回溯；指认 人名。重置全部进度请输入“重新开局”。"}
        return state, messages[action]
    if action == "rewind":
        if state["status"] == "won":
            return state, "案件已经解决。你可以查看笔记，或输入“重新开局”开始新的档案。"
        state.update(loop=state["loop"] + 1, remaining=case["minutes"], room="hall", status="playing")
        return state, "怀表倒转，雨声回到23:08。你站在门厅；所有已发现的证据和口令仍在笔记里。"
    if action == "hint":
        needed = [x for x in case["solution"]["required"] if x not in state["known"]]
        if not needed:
            return state, "你已收集到判断所需的三类证据。比较展柜权限、调拨责任和供电记录，再提出指认。"
        if "access_code" not in state["known"] and "transfer" in needed:
            return state, "林岚知道如何查阅档案室。先问到口令，可以少走一次空路。"
        return state, "下一条可查证的方向：" + catalog[needed[0]]["label"] + "。这是调查方向，不代表已经取得证据。"
    if state["status"] == "won":
        return state, "案件已经解决。输入“笔记”回顾证据，或“重新开局”开始新档案。"
    if state["status"] == "expired":
        return state, "23:17的警报已经响起，这轮无法继续调查。输入“回溯”返回23:08，保留已发现的证据。"
    cost = 0
    result = ""
    if action == "move":
        if target not in case["rooms"]:
            return state, "没有这个可前往的区域。输入“地图”查看地点。"
        if target == state["room"]:
            return state, "你已经在" + case["rooms"][target] + "，没有消耗时间。"
        if target == "archive" and "access_code" not in state["known"]:
            return state, "档案室需要查阅口令。林岚在门厅；先询问他。此次未消耗时间。"
        cost = 1
        state["room"] = target
        if target not in state["visited"]:
            state["visited"].append(target)
        result = "你来到" + case["rooms"][target] + "。"
    elif action in {"inspect", "talk"}:
        if action == "talk":
            target = {"lin": "access_code", "su": "su_statement", "zhou": "zhou_statement"}.get(target, "")
        clue = catalog.get(target)
        if clue is None or (action == "inspect" and target in {"access_code", "su_statement", "zhou_statement"}):
            return state, "没有对应的调查目标。请使用现场列出的地点、人物或物件；此次未消耗时间。"
        if clue["room"] != state["room"]:
            return state, "目标不在当前区域，请先前往" + case["rooms"][clue["room"]] + "。此次未消耗时间。"
        if clue["requires"] and clue["requires"] not in state["known"]:
            return state, "你尚未取得查阅这条记录所需的口令。此次未消耗时间。"
        if target in state["known"]:
            return state, "你再次核对了已知记录，未消耗时间：\n" + clue["text"]
        cost = clue["cost"]
        if cost > state["remaining"]:
            return state, "这项调查需要" + str(cost) + "分钟，剩余时间不足。你可以先回溯；此次未消耗时间。"
        state["known"].append(target)
        result = "【取得证据：" + clue["label"] + "】\n" + clue["text"]
    elif action == "accuse":
        if target not in case["people"]:
            return state, "请明确指认林岚、苏青或周航。此次未消耗时间。"
        missing = [x for x in case["solution"]["required"] if x not in state["known"]]
        if missing:
            return state, "证据链还不足以做出指认。请先查明展柜的开启条件、转移指令及供电情况；此次未消耗时间。"
        cost = 1
        if target == case["solution"]["suspect"]:
            state["status"] = "won"
            result = "【案件解决】\n" + case["solution"]["ending"]
        else:
            result = "现有证据无法支持对" + case["people"][target]["name"] + "的指认。你浪费了1分钟，但证据仍在。"
    else:
        return state, "未识别这条行动，未消耗时间。输入“帮助”查看命令；每次执行一条行动。"
    state["remaining"] -= cost
    state["actions"] += 1
    if state["remaining"] == 0 and state["status"] != "won":
        state["status"] = "expired"
        result += "\n23:17，警报响起。刚取得的证据已经记下；输入“回溯”继续下一轮。"
    return state, result


def public_view(case, state, event, known_rows):
    room = state["room"]
    objects = [e["label"] for e in case["evidence"] if e["room"] == room and e["id"] not in {"access_code", "su_statement", "zhou_statement"}]
    people = [p["name"] for p in case["people"].values() if p["room"] == room]
    clock = f"23:{8 + case['minutes'] - state['remaining']:02d}"
    status = {"playing": "调查中", "expired": "本轮结束，可回溯", "won": "案件已解决"}[state["status"]]
    dashboard = f"第 {state['loop']} 轮 · {clock} · 剩余 {state['remaining']} 分钟 · {case['rooms'][room]} · {status}"
    notes = [{"id": e["id"], "label": e["label"], "text": e["text"]} for e in known_rows]
    scene = "现场可调查：" + "、".join(objects) + "。可询问：" + ("、".join(people) or "无") + "。"
    if state["status"] == "won":
        suggestions = ["笔记", "重新开局"]
    elif state["status"] == "expired":
        suggestions = ["回溯", "笔记"]
    else:
        suggestions = ["调查 " + x for x in objects] + ["询问 " + x for x in people] + ["地图", "笔记", "回溯"]
    return {"event": event, "dashboard": dashboard, "scene": scene, "notes": notes, "suggestions": suggestions,
            "state": {k: state[k] for k in ("loop", "remaining", "room", "known", "status", "generation")}}
