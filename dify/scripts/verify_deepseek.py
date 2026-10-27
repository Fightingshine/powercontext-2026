"""One bounded real API request. Evidence contains no credentials or reasoning text."""
import json
import sys
from pathlib import Path

import httpx

from deepseek_config import load_deepseek_config
from prepare_runtime import ROOT, read_env

sys.path.insert(0, str(ROOT))
from dsl.prepare_narration import main as prepare
from dsl.render_answer import main as render


def main():
    config = load_deepseek_config(read_env(ROOT / ".env"))
    facts = {"dashboard": "第1轮 · 剩余9分钟 · 门厅", "event": "开始调查", "scene": "门厅", "suggestions": ["地图"],
             "state": {"room": "hall", "status": "playing"}}
    prepared = prepare(json.dumps(facts, ensure_ascii=False), 200, config["model"])
    response = httpx.post(config["base_url"] + "/chat/completions",
                          headers={"Authorization": "Bearer " + config["key"], "Content-Type": "application/json"},
                          content=prepared["model_body"].encode(), timeout=60)
    if response.status_code != 200:
        reasons = {401: "密钥校验失败", 402: "账户余额不足", 429: "请求受限"}
        raise SystemExit("DeepSeek 实际请求失败，HTTP " + str(response.status_code) + "：" + reasons.get(response.status_code, "请核对账户与接口配置"))
    data = response.json()
    choice = data["choices"][0]
    if choice.get("finish_reason") != "stop" or not choice["message"].get("content"):
        raise SystemExit("DeepSeek 未返回完整的最终正文；未将其记为验证通过。")
    displayed = render(prepared["verified"], response.text, 200, True)["answer"]
    result = {"provider": "DeepSeek", "url": config["base_url"] + "/chat/completions", "http_status": 200,
              "requested_model": config["model"], "returned_model": data.get("model"), "completion_id": data.get("id"),
              "finish_reason": choice["finish_reason"], "content": choice["message"]["content"], "usage": data.get("usage", {}),
              "rendered_as_ai": "现场氛围 · AI" in displayed}
    (ROOT / "evidence" / "deepseek-api.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k: result[k] for k in ("provider", "http_status", "requested_model", "returned_model", "rendered_as_ai", "usage")}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
