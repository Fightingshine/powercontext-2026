import json


def main(body: str, status_code: int, model: str) -> dict:
    if status_code != 200:
        # A transport failure cannot be called a successful or rolled-back game action.
        text = "现场连接暂时中断，本次行动的提交结果尚未确认。请先输入“查看”核对进度，再决定下一步。"
        return {"verified": text, "model_body": json.dumps({"model": model, "messages": [{"role": "user", "content": "用一句中文描写雨夜的气氛，不涉及人物、事件或线索。"}], "stream": False, "think": False, "options": {"num_predict": 80}}), "ok": False}
    data = json.loads(body)
    verified = "**" + data["dashboard"] + "**\n\n" + data["event"] + "\n\n" + data["scene"]
    verified += "\n\n可输入：" + " · ".join("`" + x + "`" for x in data["suggestions"])
    prompt = "你为雨夜博物馆侦探游戏写一句15至40字的第二人称氛围描写。只写感官或心理感受，不提供线索，不出现人名、物件名、具体数字、行动建议、结局或因果判断。不要输出思考过程。"
    user = "当前地点：" + data["state"]["room"] + "。情绪基调：" + ("释然" if data["state"]["status"] == "won" else "悬疑、克制")
    request = {"model": model, "stream": False, "think": False,
               "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": user}],
               "options": {"temperature": 0.4, "num_predict": 110, "num_ctx": 2048}}
    return {"verified": verified, "model_body": json.dumps(request, ensure_ascii=False), "ok": True}
