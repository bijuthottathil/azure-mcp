"""The agents' web service: POST /ask. Open /docs in a browser to try it."""

import logging
import os
from typing import Annotated, Any

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

from .supervisor import SPECIALISTS, AgentName, build_graph, load_model
from .users import Caller, Callers, create_verifier

logger = logging.getLogger(__name__)
key_header = APIKeyHeader(
    name="X-API-Key", auto_error=False
)  # Adds Authorize to /docs. Callers does the check.


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=2000, examples=["What should I do about CP-201?"])
    agents: list[AgentName] | None = Field(
        None,
        min_length=1,
        description="Only these agents may work on it. All that you may use when left out.",
    )


class Agent(BaseModel):
    name: str
    title: str
    about: str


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
    callers = Callers(os.environ["AGENTS_API_KEY"], create_verifier())
    Who = Annotated[Caller, Depends(callers)]

    @app.get("/healthz")
    async def healthz() -> str:
        return "ok"

    @app.get("/agents", dependencies=[Security(key_header)])
    async def agents(caller: Who) -> list[Agent]:
        mine = [SPECIALISTS[name] for name in caller.may_use]
        return [Agent(name=a.name, title=a.title, about=a.about) for a in mine]

    @app.post("/ask", dependencies=[Security(key_header)])
    async def ask(body: Question, caller: Who) -> Answer:
        chosen = body.agents or list(caller.may_use)
        if not chosen or not set(chosen) <= set(caller.may_use):
            logger.warning("who=%s asked for agents=%s outcome=refused", caller.who, chosen)
            raise HTTPException(403, "You may not use all of these agents.")
        logger.info("who=%s agents=%s", caller.who, chosen)
        state: dict[str, Any] = await graph.ainvoke(
            {"question": body.question, "allowed": chosen, "may_use": list(caller.may_use)}
        )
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
