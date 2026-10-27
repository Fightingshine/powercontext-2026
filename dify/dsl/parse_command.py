"""Source embedded into Dify's input-processing Code node."""
import json
import re


def main(query: str, user_id: str, request_id: str, slot: str = "default") -> dict:
    text = query.strip().strip("。！？!?，,")
    text = re.sub(r"^(?:我想要|我想|我要|请先|请|先)", "", text).strip()
    rooms = {"门厅": "hall", "大厅": "hall", "展厅": "gallery", "档案室": "archive", "机房": "workshop"}
    objects = {"展柜": "cabinet", "监控": "camera", "值班表": "roster", "调拨单": "transfer", "供电日志": "power_log"}
    people = {"林岚": "lin", "苏青": "su", "周航": "zhou"}
    simple = {"开始": "look", "开始调查": "look", "查看": "look", "现场": "look", "笔记": "notes", "证据": "notes",
              "地图": "map", "帮助": "help", "提示": "hint", "回溯": "rewind", "时间回溯": "rewind", "重新开局": "restart"}
    action, target = simple.get(text, "unknown"), ""
    for prefixes, candidates, kind in [(("前往", "去", "进入"), rooms, "move"),
                                        (("调查", "查看", "检查"), objects, "inspect"),
                                        (("询问", "问", "对话"), people, "talk"),
                                        (("指认", "指控"), people, "accuse")]:
        for prefix in prefixes:
            if text.startswith(prefix):
                candidate = text[len(prefix):].strip(" ：:")
                if candidate in candidates:
                    action, target = kind, candidates[candidate]
    if text in rooms:
        action, target = "move", rooms[text]
    body = {"user_id": user_id, "slot": slot.strip() or "default", "request_id": request_id, "action": action, "target": target}
    return {"body": json.dumps(body, ensure_ascii=False), "action": action}
