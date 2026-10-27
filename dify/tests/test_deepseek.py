import json

import pytest

from dsl.prepare_narration import main as prepare
from dsl.render_answer import main as render
from scripts.build_dsl import build
from scripts.deepseek_config import load_deepseek_config


@pytest.fixture(autouse=True)
def isolate_config(monkeypatch):
    for name in ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL"):
        monkeypatch.delenv(name, raising=False)


def test_request_is_bounded_deepseek_chat_completion_without_hidden_evidence():
    facts = {"dashboard": "门厅，9分钟", "event": "开始调查", "scene": "门厅", "suggestions": ["地图"],
             "state": {"room": "hall", "status": "playing"}, "notes": [{"text": "不应发送的原始证据"}]}
    result = prepare(json.dumps(facts, ensure_ascii=False), 200, "deepseek-flash")
    request = json.loads(result["model_body"])
    assert request["model"] == "deepseek-flash"
    assert request["thinking"] == {"type": "disabled"}
    assert request["stream"] is False and request["max_tokens"] == 160
    assert "options" not in request and "think" not in request
    assert "不应发送的原始证据" not in result["model_body"]


def test_response_uses_final_content_and_never_reasoning_or_truncated_content():
    phrase = "你听见雨声在窗沿轻轻碎开，凉意掠过指尖。"
    response = {"choices": [{"message": {"content": phrase, "reasoning_content": "不得展示的推理内容"}, "finish_reason": "stop"}]}
    answer = render("确定事实", json.dumps(response, ensure_ascii=False), 200, True)["answer"]
    assert phrase in answer and "现场氛围 · AI" in answer
    assert "不得展示的推理内容" not in answer
    response["choices"][0]["finish_reason"] = "length"
    assert phrase not in render("确定事实", json.dumps(response), 200, True)["answer"]


@pytest.mark.parametrize("body,status", [("{}", 401), ("{}", 402), ("{}", 429), ("{}", 0), ('{"choices":[]}', 200),
                                        ('{"choices":[{"message":{"content":null},"finish_reason":"stop"}]}', 200)])
def test_provider_error_keeps_verified_game_state(body, status):
    answer = render("确定事实", body, status, True)["answer"]
    assert "确定事实" in answer and "现场氛围 · AI" not in answer


def test_missing_key_and_unexpected_destination_are_rejected_before_publishing():
    with pytest.raises(ValueError, match="DEEPSEEK_API_KEY"):
        load_deepseek_config({})
    for base in ["http://api.deepseek.com", "https://api.deepseek.com.attacker.invalid", "https://api.deepseek.com?key=x", "https://localhost"]:
        with pytest.raises(ValueError, match="官方"):
            load_deepseek_config({"DEEPSEEK_API_KEY": "unit-test-not-a-real-key", "DEEPSEEK_BASE_URL": base})
    configured = load_deepseek_config({"DEEPSEEK_API_KEY": '"unit-test-not-a-real-key"', "DEEPSEEK_BASE_URL": "https://api.deepseek.com/v1/"})
    assert configured["key"] == "unit-test-not-a-real-key" and configured["base_url"] == "https://api.deepseek.com/v1"


def test_portable_dsl_has_empty_secret_and_bearer_auth_outside_request_body():
    definition = build()
    variables = {v["name"]: v for v in definition["workflow"]["environment_variables"]}
    assert variables["DEEPSEEK_API_KEY"]["value_type"] == "secret"
    assert variables["DEEPSEEK_API_KEY"]["value"] == ""
    narrator = next(n["data"] for n in definition["workflow"]["graph"]["nodes"] if n["id"] == "narrator")
    assert narrator["authorization"]["config"] == {"type": "bearer", "api_key": "{{#env.DEEPSEEK_API_KEY#}}"}
    assert "DEEPSEEK_API_KEY" not in json.dumps(narrator["body"])
