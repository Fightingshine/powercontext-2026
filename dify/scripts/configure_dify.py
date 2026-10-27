"""Initialize the dedicated local Dify, import DSL and publish locally via console APIs.

This script refuses remote hosts and never writes credentials to the delivery evidence.
"""
import argparse
import base64
import json
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
import yaml

from prepare_runtime import ROOT, read_env, write_private
from deepseek_config import load_deepseek_config


def checked(response):
    if response.is_error:
        raise RuntimeError(f"Dify HTTP {response.status_code}: {response.text[:1200]}")
    return response.json()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime-dir", type=Path, default=ROOT / ".runtime")
    args = parser.parse_args()
    backend = read_env(ROOT / ".env")
    deepseek = load_deepseek_config(backend)
    access_path = args.runtime_dir / "access.local.json"
    access = json.loads(access_path.read_text())
    base = access["base_url"]
    if urlparse(base).hostname not in {"localhost", "127.0.0.1"}:
        raise ValueError("This bootstrap only supports the dedicated local Dify instance")
    with httpx.Client(base_url=base, timeout=60) as client:
        for attempt in range(60):
            try:
                response = client.get("/console/api/setup")
                if response.status_code == 200:
                    setup = response.json()
                    break
                if response.status_code not in {502, 503, 504}:
                    checked(response)
            except httpx.TransportError:
                pass
            time.sleep(1)
        else:
            raise RuntimeError("Dify 尚未就绪，请检查 API 容器日志和数据库迁移状态。")
        if setup["step"] == "not_started":
            checked(client.post("/console/api/setup", json={"email": access["email"], "name": "回声档案开发者",
                                                            "password": access["password"], "language": "zh-Hans"}))
        checked(client.post("/console/api/login", json={"email": access["email"],
                    "password": base64.b64encode(access["password"].encode()).decode(), "remember_me": True}))
        for cookie in client.cookies.jar:
            if "csrf" in cookie.name.lower():
                client.headers["X-CSRF-Token"] = cookie.value
        document = yaml.safe_load((ROOT / "dsl" / "echo-archive.chatflow.yml").read_text())
        for variable in document["workflow"]["environment_variables"]:
            if variable["name"] == "ECHO_API_TOKEN":
                variable["value"] = backend["ECHO_API_TOKEN"]
            elif variable["name"] == "DEEPSEEK_API_KEY":
                variable["value"] = deepseek["key"]
            elif variable["name"] == "DEEPSEEK_BASE_URL":
                variable["value"] = deepseek["base_url"]
            elif variable["name"] == "DEEPSEEK_MODEL":
                variable["value"] = deepseek["model"]
        payload = {"mode": "yaml-content", "yaml_content": yaml.safe_dump(document, allow_unicode=True, sort_keys=False)}
        if access.get("app_id"):
            payload["app_id"] = access["app_id"]
        imported = checked(client.post("/console/api/apps/imports", json=payload))
        if imported["status"] == "pending":
            imported = checked(client.post("/console/api/apps/imports/" + imported["id"] + "/confirm"))
        if imported["status"] not in {"completed", "completed-with-warnings"}:
            raise RuntimeError("DSL import did not complete: " + json.dumps(imported, ensure_ascii=False))
        app_id = imported["app_id"]
        access["app_id"] = app_id
        write_private(access_path, json.dumps(access, ensure_ascii=False, indent=2))
        published = checked(client.post(f"/console/api/apps/{app_id}/workflows/publish", json={"marked_name": "比赛交付", "marked_comment": "回声档案完整流程"}))
        keys = checked(client.get(f"/console/api/apps/{app_id}/api-keys"))["data"]
        if not keys:
            keys = [checked(client.post(f"/console/api/apps/{app_id}/api-keys"))]
        access["api_key"] = keys[0]["token"]
        detail = checked(client.get(f"/console/api/apps/{app_id}"))
        code = detail.get("site", {}).get("code")
        access["play_url"] = base + "/chat/" + code if code else base + "/app/" + app_id + "/workflow"
        write_private(access_path, json.dumps(access, ensure_ascii=False, indent=2))
        public = {"dify_version": "1.18.0", "app_id": app_id, "import_status": imported["status"],
                  "publish_result": published.get("result"), "local_play_url": access["play_url"],
                  "plugins": [], "model": "DeepSeek/" + deepseek["model"], "model_base_url": deepseek["base_url"], "model_call_node": "HTTP Request"}
        (ROOT / "evidence" / "dify-import.json").write_text(json.dumps(public, ensure_ascii=False, indent=2))
        print(json.dumps(public, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
