"""Manuals, procedures, safety rules and repair reports. The PDFs are in Azure storage, and their text is in MongoDB."""

import logging
import os
from functools import cache
from typing import Annotated, Any, Literal

from fastmcp.exceptions import ToolError
from openai import AsyncOpenAI, OpenAIError
from pydantic import Field

from mcp_servers.digital_twin_mongodb.tools import database, explain_errors

from . import config

logger = logging.getLogger(__name__)
# Below this, the closest text is about something else. From 0 to 1, and unrelated questions get about 0.6.
CLOSE_ENOUGH = 0.66
MachineType = Annotated[
    Literal["compressor", "gas turbine"] | None,
    Field(description="Only documents for this kind of machine, and those for every machine. CP- is a compressor, GT- a gas turbine"),
]  # fmt: skip
SHOWN = {
    "_id": 0, "document_id": 1, "title": 1, "type": 1, "version": 1, "applies_to": 1, "asset_id": 1, "file": 1,
}  # fmt: skip


@cache
def _openai() -> AsyncOpenAI:
    if not os.environ.get("OPENAI_API_KEY"):
        raise ToolError("The documents can't be searched. Set OPENAI_API_KEY for the gateway.")
    return AsyncOpenAI(timeout=20)


async def _vector(text: str) -> list[float]:
    try:
        made = await _openai().embeddings.create(model=config.MODEL, input=text, dimensions=config.DIMENSIONS)
    except OpenAIError as error:
        logger.exception("The question couldn't be turned into a vector")
        raise ToolError(f"The documents can't be searched now ({type(error).__name__}).") from error
    return made.data[0].embedding


async def _nothing_loaded() -> bool:
    return await database()[config.COLLECTION].find_one({}, {"_id": 1}) is None


NOT_LOADED = "No documents have been loaded. Run scripts/load_documents.py."


@explain_errors
async def search(
    question: Annotated[
        str, Field(min_length=3, max_length=500, description="What to look for, in plain words")
    ],
    machine_type: MachineType = None,
    limit: Annotated[int, Field(ge=1, le=10)] = 6,
) -> list[dict[str, Any]]:
    """Search the approved manuals, procedures, safety rules, guides and repair reports by meaning.

    Gives passages, best first, with their document, version and page. A report's asset_id is the machine it is about.
    The nearest passages can be about another part or job, and then they don't answer the question. In that case, or when
    the list is empty, no document covers it: say so, and don't fill the gap.
    """
    match = {"applies_to": {"$in": [machine_type, config.EVERY_MACHINE]}} if machine_type else {}
    pipeline = [
        {"$vectorSearch": {"index": config.INDEX, "path": "embedding", "queryVector": await _vector(question),
                           "numCandidates": 200, "limit": limit, "filter": match}},
        {"$project": SHOWN | {"page": 1, "text": 1, "score": {"$round": [{"$meta": "vectorSearchScore"}, 3]}}},
    ]  # fmt: skip
    found = await (await database()[config.COLLECTION].aggregate(pipeline)).to_list()
    if not found and await _nothing_loaded():
        raise ToolError(NOT_LOADED)
    return [passage for passage in found if passage["score"] >= CLOSE_ENOUGH]


@explain_errors
async def get(
    document_id: Annotated[str, Field(max_length=100, description="Such as SOP-CP-004")],
) -> dict[str, Any]:
    """Read one whole document, for example to get every step of a procedure and all its warnings."""
    chunks = database()[config.COLLECTION].find(
        {"document_id": document_id.strip().upper()}, SHOWN | {"page": 1, "text": 1}
    )
    parts = await chunks.sort("number", 1).to_list()
    if not parts:
        raise ToolError("No approved document has that ID.")
    about = {key: parts[0][key] for key in SHOWN if key in parts[0]}
    return about | {"passages": [{"page": part["page"], "text": part["text"]} for part in parts]}


@explain_errors
async def list_all(machine_type: MachineType = None) -> list[dict[str, Any]]:
    """List the approved documents, without their text."""
    match = {"applies_to": {"$in": [machine_type, config.EVERY_MACHINE]}} if machine_type else {}
    pipeline = [{"$match": match | {"number": 0}}, {"$sort": {"document_id": 1}}, {"$project": SHOWN}]
    found = await (await database()[config.COLLECTION].aggregate(pipeline)).to_list()
    if not found and await _nothing_loaded():
        raise ToolError(NOT_LOADED)
    return found
