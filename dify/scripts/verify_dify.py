"""Exercise the published Chatflow, not a stand-in workflow or fake LLM."""
import argparse
import json
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
SOLUTION = ["开始", "询问 林岚", "前往 展厅", "调查 展柜", "前往 档案室", "调查 调拨单", "回溯",
            "前往 机房", "调查 供电日志", "指认 苏青", "笔记"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime-dir", type=Path, default=ROOT / ".runtime")
    args = parser.parse_args()
    access = json.loads((args.runtime_dir / "access.local.json").read_text())
    user = "acceptance-" + uuid.uuid4().hex[:12]
    conversation = ""
    records = []
    with httpx.Client(timeout=150) as client:
        for query in SOLUTION:
            started = time.monotonic()
            response = client.post(access["base_url"] + "/v1/chat-messages",
                headers={"Authorization": "Bearer " + access["api_key"]},
                json={"inputs": {"archive_slot": "acceptance"}, "query": query, "response_mode": "blocking",
                      "conversation_id": conversation, "user": user})
            response.raise_for_status()
            data = response.json()
            conversation = data["conversation_id"]
            record = {"query": query, "answer": data["answer"], "message_id": data.get("message_id"),
                      "conversation_id": conversation, "latency_seconds": round(time.monotonic() - started, 3),
                      "workflow_run_id": data.get("workflow_run_id"), "metadata": data.get("metadata", {})}
            records.append(record)
            (ROOT / "evidence" / "dify-playthrough.json").write_text(json.dumps({"provider": "DeepSeek", "user": user, "turns": records}, ensure_ascii=False, indent=2))
            print(query + " -> " + data["answer"][:100].replace("\n", " "), flush=True)
            if "提交结果尚未确认" in data["answer"]:
                raise AssertionError("Backend action failed; inspect actual Dify trace")
        assert "案件已解决" in records[-2]["answer"]
        assert "调拨单" in records[-1]["answer"] and "供电日志" in records[-1]["answer"]
        assert any("现场氛围 · AI" in record["answer"] for record in records), "全部回合均为固定氛围，不能据此声称模型验证通过"
        # New conversation, same end-user and slot: persistence is independent of chat history.
        response = client.post(access["base_url"] + "/v1/chat-messages",
            headers={"Authorization": "Bearer " + access["api_key"]},
            json={"inputs": {"archive_slot": "acceptance"}, "query": "查看", "response_mode": "blocking", "user": user})
        response.raise_for_status()
        resumed = response.json()
        assert "案件已解决" in resumed["answer"]
        (ROOT / "evidence" / "dify-resume.json").write_text(json.dumps({"same_user": user, "new_conversation": resumed["conversation_id"], "answer": resumed["answer"]}, ensure_ascii=False, indent=2))
    print("真实 Dify 全流程与跨会话续玩通过。")


if __name__ == "__main__":
    main()
