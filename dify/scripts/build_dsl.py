"""Generate a portable Dify 1.18.0 Chatflow without third-party plugins."""
from pathlib import Path
import uuid
import yaml

ROOT = Path(__file__).resolve().parents[1]


def variable(name, selector):
    return {"variable": name, "value_selector": selector, "value_type": "string"}


def node(key, title, kind, x, data):
    return {"id": key, "type": "custom", "position": {"x": x, "y": 200}, "width": 244,
            "sourcePosition": "right", "targetPosition": "left",
            "data": {"type": kind, "title": title, "desc": "", **data}}


def code(key, title, x, source, inputs, outputs):
    return node(key, title, "code", x, {"code_language": "python3", "code": (ROOT / "dsl" / source).read_text(),
                                      "variables": inputs, "outputs": {k: {"type": v, "children": None} for k, v in outputs.items()}})


def http(key, title, x, url, body, auth_secret=None, retries=0):
    return node(key, title, "http-request", x,
                {"method": "post", "url": url, "headers": "Content-Type:application/json", "params": "",
                 "authorization": {"type": "api-key", "config": {"type": "bearer", "api_key": "{{#env." + auth_secret + "#}}"}} if auth_secret else {"type": "no-auth"},
                 "body": {"type": "raw-text", "data": [{"key": "", "type": "text", "value": body}]},
                 "timeout": {"connect": 5, "read": 45, "write": 10}, "ssl_verify": True,
                 "retry_config": {"retry_enabled": retries > 0, "max_retries": retries, "retry_interval": 1000},
                 "error_strategy": "default-value", "default_value": [
                     {"key": "body", "type": "string", "value": "{}"},
                     {"key": "status_code", "type": "number", "value": 0},
                     {"key": "headers", "type": "object", "value": {}}]})


def build():
    nodes = [node("start", "开始调查", "start", 0, {"variables": [
        {"variable": "archive_slot", "label": "档案代号（同一玩家同代号可续玩）", "type": "text-input", "required": False, "max_length": 40, "default": "default", "options": []}]}),
        code("command", "理解行动与安全编码", 310, "parse_command.py", [
            variable("query", ["sys", "query"]), variable("user_id", ["sys", "user_id"]),
            variable("request_id", ["sys", "workflow_run_id"]), variable("slot", ["start", "archive_slot"])], {"body": "string", "action": "string"}),
        http("engine", "seekdb · 执行行动并读取证据", 620, "{{#env.ECHO_API_URL#}}/v1/turns", "{{#command.body#}}", auth_secret="ECHO_API_TOKEN", retries=2),
        code("facts", "分离确定事实与叙事输入", 930, "prepare_narration.py", [variable("body", ["engine", "body"]), variable("status_code", ["engine", "status_code"]), variable("model", ["env", "DEEPSEEK_MODEL"])], {"verified": "string", "model_body": "string", "ok": "boolean"}),
        http("narrator", "DeepSeek · 生成现场氛围", 1240, "{{#env.DEEPSEEK_BASE_URL#}}/chat/completions", "{{#facts.model_body#}}", auth_secret="DEEPSEEK_API_KEY"),
        code("render", "校验叙事并呈现调查结果", 1550, "render_answer.py", [variable("verified", ["facts", "verified"]), variable("body", ["narrator", "body"]), variable("status_code", ["narrator", "status_code"]), variable("ok", ["facts", "ok"])], {"answer": "string"}),
        node("answer", "呈现现场", "answer", 1860, {"answer": "{{#render.answer#}}", "variables": []})]
    edges = [{"id": a["id"] + "-" + b["id"], "type": "custom", "source": a["id"], "target": b["id"], "sourceHandle": "source", "targetHandle": "target",
              "data": {"sourceType": a["data"]["type"], "targetType": b["data"]["type"], "isInIteration": False, "isInLoop": False}} for a, b in zip(nodes, nodes[1:])]
    envs = [("ECHO_API_URL", "http://echo-api:8787", "string"), ("ECHO_API_TOKEN", "", "secret"),
            ("DEEPSEEK_BASE_URL", "https://api.deepseek.com", "string"), ("DEEPSEEK_MODEL", "deepseek-flash", "string"),
            ("DEEPSEEK_API_KEY", "", "secret")]
    features = {"opening_statement": "23:08。海岬博物馆的雨夜，距离警报还有九分钟。\n\n调查会消耗时间，怀表允许回溯，亲自查到的事实会留在笔记里。每次输入一条行动；你也可以随时查看地图、笔记或请求提示。\n\n输入“开始”，建立你的调查档案。",
                "suggested_questions": ["开始", "帮助", "地图"], "suggested_questions_after_answer": {"enabled": False},
                "speech_to_text": {"enabled": False}, "text_to_speech": {"enabled": False},
                "retriever_resource": {"enabled": False}, "sensitive_word_avoidance": {"enabled": False}, "file_upload": {"enabled": False}}
    return {"kind": "app", "version": "0.7.0", "dependencies": [],
            "app": {"name": "回声档案：23:17", "description": "一场九分钟的雨夜调查。时间可以重来，亲自查到的事实会留下。Dify 编排行动与AI叙事，seekdb保存真实进度和证据。", "mode": "advanced-chat", "icon": "🕰️", "icon_background": "#E8E4DA", "use_icon_as_answer_icon": False},
            "workflow": {"conversation_variables": [], "environment_variables": [
                {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, "echo-archive/" + name)), "name": name, "value": value, "value_type": kind, "selector": ["env", name], "description": ""} for name, value, kind in envs],
                "features": features, "graph": {"nodes": nodes, "edges": edges, "viewport": {"x": 0, "y": 0, "zoom": 0.7}}}}


if __name__ == "__main__":
    destination = ROOT / "dsl" / "echo-archive.chatflow.yml"
    destination.write_text(yaml.safe_dump(build(), allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(destination)
