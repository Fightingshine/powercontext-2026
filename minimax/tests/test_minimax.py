import json
from pathlib import Path

import anthropic
import httpx2
import pytest

from sdd_context.minimax import MiniMaxConfig, ModelExecutionError, extract_code, generate, validate_candidate

ROOT = Path(__file__).resolve().parent.parent

KEY = "unit-test-only-not-a-real-key"
MODEL = "MiniMax-M3.1-Flash"


def response(
    *, stop="end_turn", text="def list_tickets(tickets, *, status=None, offset=0, limit=20):\n    return []\n"
):
    return {
        "id": "msg-unit-test",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "stop_reason": stop,
        "stop_sequence": None,
        "content": [
            {"type": "thinking", "thinking": "unit-test-private-thinking", "signature": "ignored"},
            {"type": "text", "text": text},
        ],
        "usage": {"input_tokens": 100, "output_tokens": 25},
    }


def client(handler):
    return anthropic.DefaultHttpxClient(
        transport=httpx2.MockTransport(handler), follow_redirects=False, trust_env=False
    )


def test_request_uses_own_key_and_response_record_excludes_key_and_thinking(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "unrelated-global-token")
    sent = []

    def handler(request):
        sent.append(request)
        return httpx2.Response(200, json=response(), headers={"request-id": "req-unit-test"})

    result = generate(
        {"task": "ticket status", "sources": []}, MiniMaxConfig(KEY), tmp_path / "model", http_client=client(handler)
    )
    assert len(sent) == 1
    assert str(sent[0].url) == "https://api.minimax.cn/anthropic/v1/messages"
    assert sent[0].headers["authorization"] == "Bearer " + KEY
    assert sent[0].headers["anthropic-version"] == "2023-06-01"
    assert json.loads(sent[0].content)["messages"][0]["content"].endswith('{"sources":[],"task":"ticket status"}')
    assert result["record"]["response_id"] == "msg-unit-test"
    saved = "".join(path.read_text() for path in (tmp_path / "model").glob("*.json"))
    assert KEY not in saved and "unit-test-private-thinking" not in saved
    assert result["record"]["thinking_omitted"]


@pytest.mark.parametrize("status", [401, 429, 503, 307])
def test_errors_and_redirects_do_not_retry_or_leak_provider_body(tmp_path, status):
    sent = []

    def handler(request):
        sent.append(request)
        return httpx2.Response(status, json={"error": {"message": KEY}}, headers={"location": "https://other.example"})

    with pytest.raises(ModelExecutionError) as captured:
        generate({"task": "ticket"}, MiniMaxConfig(KEY), tmp_path / "model", http_client=client(handler))
    assert len(sent) == 1 and KEY not in str(captured.value)
    assert KEY not in (tmp_path / "model/failure.json").read_text()


def test_incomplete_model_output_is_never_executed(tmp_path):
    with pytest.raises(ModelExecutionError, match="完整"):
        generate(
            {"task": "ticket"},
            MiniMaxConfig(KEY),
            tmp_path / "model",
            http_client=client(lambda _: httpx2.Response(200, json=response(stop="max_tokens"))),
        )
    assert not (tmp_path / "model/service.py").exists()


def test_config_rejects_unverified_endpoints_and_hides_key():
    assert KEY not in repr(MiniMaxConfig(KEY))
    for base in (
        "https://api.minimax.cn/anthropic?key=x",
        "https://other.example/anthropic",
        "http://api.minimax.cn/anthropic",
    ):
        with pytest.raises(ValueError):
            MiniMaxConfig(KEY, base_url=base)


def test_config_reads_private_file_without_changing_other_provider_environment(tmp_path, monkeypatch):
    monkeypatch.delenv("MINIMAX_API_KEY", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "unrelated-key")
    path = tmp_path / "model.env"
    path.write_text(f'MINIMAX_API_KEY="{KEY}"\nMINIMAX_MODEL={MODEL}\n')
    assert MiniMaxConfig.from_file(path).api_key == KEY


def test_candidate_gate_accepts_pure_reference():
    validate_candidate(
        (ROOT / "sample/reference_after/service.py").read_text(),
        (ROOT / "sample/project/ticket_app/service.py").read_text(),
    )


def test_candidate_gate_accepts_finite_split_iteration():
    source = """VALID_STATUSES = {"open", "done", "in_progress"}
def list_tickets(tickets, *, status=None, offset=0, limit=20):
    values = set()
    for part in status.split(","):
        values.add(part.strip())
    return []
"""
    validate_candidate(source, (ROOT / "sample/project/ticket_app/service.py").read_text())


def test_saved_response_extraction_preserves_original_code():
    source = "def list_tickets(tickets, *, status=None, offset=0, limit=20):\n    return []\n"
    for wrapped in (source, "```python\n" + source + "```\n"):
        saved_record = {"stop_reason": "end_turn", "content": [{"type": "text", "text": wrapped}]}
        assert extract_code(saved_record) == source


@pytest.mark.parametrize(
    "source",
    [
        "import os\n" + "def list_tickets(tickets, *, status=None, offset=0, limit=20):\n    return []\n",
        "def list_tickets(tickets, *, status=None, offset=0, limit=20):\n    return open('/etc/passwd').read()\n",
        "def list_tickets(tickets, *, status=None, offset=0, limit=20):\n    return tickets.__class__\n",
        "def list_tickets(tickets, *, status=None, offset=0, limit=20):\n    return list_tickets(tickets)\n",
        "def list_tickets(tickets, status=None):\n    return []\n",
    ],
)
def test_candidate_gate_blocks_external_effects_and_changed_signature(source):
    with pytest.raises(ValueError):
        validate_candidate(source, (ROOT / "sample/project/ticket_app/service.py").read_text())
