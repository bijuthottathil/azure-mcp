"""The agents' web service: POST /ask. Open /docs in a browser to try it."""

import hmac
import logging
import os
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

from .supervisor import build_graph, load_model

key_header = APIKeyHeader(name="X-API-Key")


def check_key(given: str = Depends(key_header)) -> None:
    if not hmac.compare_digest(given.encode(), os.environ["AGENTS_API_KEY"].encode()):
        raise HTTPException(401, "Wrong X-API-Key.")


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=2000, examples=["What should I do about CP-201?"])


class Step(BaseModel):
    agent: str
    task: str
    tools: list[str]


class Answer(BaseModel):
    answer: str
    mode: str
    steps: list[Step]


def create_app() -> FastAPI:
    if len(os.environ.get("AGENTS_API_KEY", "")) < 32:
        raise SystemExit("Set AGENTS_API_KEY to at least 32 characters. See scripts/setup_env.py.")
    model = load_model()
    graph = build_graph(model)
    app = FastAPI(title="Digital twin agents")

    @app.get("/healthz")
    async def healthz() -> str:
        return "ok"

    @app.post("/ask", dependencies=[Depends(check_key)])
    async def ask(body: Question) -> Answer:
        state: dict[str, Any] = await graph.ainvoke({"question": body.question})
        return Answer(
            answer=state["answer"],
            mode=f"model {os.environ['MODEL']}" if model else "scripted, no model",
            steps=[Step(**{k: f[k] for k in ("agent", "task", "tools")}) for f in state.get("findings", [])],
        )

    return app


if __name__ == "__main__":
    logging.basicConfig(format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("agents").setLevel(logging.INFO)
    uvicorn.run(
        create_app(), host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8300"))
    )
