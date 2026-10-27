import hmac
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .store import RequestConflict, Store

logger = logging.getLogger("echo_archive")
CASE = json.loads(Path(__file__).with_name("case.json").read_text(encoding="utf-8"))


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: str = Field(min_length=1, max_length=200)
    slot: str = Field(default="default", min_length=1, max_length=40)
    request_id: str = Field(min_length=1, max_length=128)
    action: Literal["look", "help", "notes", "map", "rewind", "hint", "move", "inspect", "talk", "accuse", "restart", "unknown"]
    target: str = Field(default="", max_length=64)


def authorize(authorization: str = Header(default="")):
    token = os.environ["ECHO_API_TOKEN"]
    if not hmac.compare_digest(authorization, "Bearer " + token):
        raise HTTPException(401, "需要有效的作品后端访问令牌。")


def create_app(store=None):
    store = store or Store(CASE)

    @asynccontextmanager
    async def lifespan(app):
        if len(os.getenv("ECHO_API_TOKEN", "")) < 24:
            raise RuntimeError("请设置至少24字符的 ECHO_API_TOKEN；脚本会在本地自动生成。")
        store.initialize()
        yield

    app = FastAPI(title="回声档案规则与证据服务", version="1.0.0", lifespan=lifespan)

    @app.get("/health")
    def health():
        return store.health()

    @app.post("/v1/turns", dependencies=[Depends(authorize)])
    def turn(payload: Turn):
        try:
            result = store.turn(payload.model_dump())
        except RequestConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        logger.info("turn player=%s request=%s action=%s status=%s version=%s", result["player_ref"],
                    result["request_id"], payload.action, result["state"]["status"], result["state_version"])
        return result

    return app


app = create_app()
