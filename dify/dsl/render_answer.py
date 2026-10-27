import json
import re


def main(verified: str, body: str, status_code: int, ok: bool) -> dict:
    if not ok:
        return {"answer": verified}
    atmosphere = "雨声贴着玻璃滑落。你把呼吸放轻，重新看向眼前。"
    generated = False
    try:
        if status_code == 200:
            response = json.loads(body)
            choice = response["choices"][0]
            value = choice["message"]["content"] if choice.get("finish_reason") == "stop" else ""
            if not isinstance(value, str):
                value = ""
            value = re.sub(r"<think>.*?</think>", "", value, flags=re.S).strip().strip('“”"')
            forbidden = r"[0-9]|苏青|林岚|周航|调拨|供电|管理员|展柜|凶手|真相|指认|证据|答案|回溯|解锁|嫌疑|档案|凶案"
            if 8 <= len(value) <= 90 and not re.search(forbidden, value):
                atmosphere, generated = value, True
    except (ValueError, TypeError, AttributeError, KeyError, IndexError):
        pass
    label = "现场氛围 · AI" if generated else "现场氛围"
    return {"answer": "> " + label + "：" + atmosphere + "\n\n" + verified}
