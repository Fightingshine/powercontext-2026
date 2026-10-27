"""Confirm actual service restart and continuation through the published Dify API."""
import argparse
import json
import subprocess
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime-dir", type=Path, default=ROOT / ".runtime")
    args = parser.parse_args()
    access = json.loads((args.runtime_dir / "access.local.json").read_text())
    playthrough = json.loads((ROOT / "evidence" / "dify-playthrough.json").read_text())
    started = time.monotonic()
    subprocess.run(["docker", "compose", "-p", "oceanbase2026-echo", "restart", "echo-api"], cwd=ROOT, check=True)
    with httpx.Client(timeout=60) as client:
        for _ in range(60):
            try:
                if client.get("http://localhost:8787/health").status_code == 200:
                    break
            except httpx.TransportError:
                pass
            time.sleep(0.5)
        else:
            raise RuntimeError("Backend did not become healthy after restart")
        response = client.post(access["base_url"] + "/v1/chat-messages",
            headers={"Authorization": "Bearer " + access["api_key"]},
            json={"inputs": {"archive_slot": "acceptance"}, "query": "笔记", "response_mode": "blocking", "user": playthrough["user"]})
        response.raise_for_status()
        value = response.json()
        assert "案件已解决" in value["answer"]
        assert "剩余 5 分钟" in value["answer"]
        for fact in ["调拨单", "供电日志", "展柜", "林岚的口令"]:
            assert fact in value["answer"]
        unauthorized = client.post("http://localhost:8787/v1/turns", json={})
        assert unauthorized.status_code == 401
        result = {"backend_restarted": True, "request_via": "published Dify API", "same_api_user": playthrough["user"],
                  "answer": value["answer"], "elapsed_seconds": round(time.monotonic()-started, 3),
                  "unauthorized_request_status": unauthorized.status_code}
        (ROOT / "evidence" / "restart-and-auth.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print("实际重启后通过 Dify 回查原有进度和全部证据；未授权请求返回401。")


if __name__ == "__main__":
    main()
