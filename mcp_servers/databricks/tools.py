"""Equipment manuals, maintenance procedures and guides, found with Databricks Vector Search."""

import logging
from typing import Annotated, Any, Literal

from anyio import to_thread
from fastmcp.exceptions import ToolError
from pydantic import Field

from . import tables
from .vector_search import index

AssetId = Annotated[str | None, Field(description="Such as K-101")]
logger = logging.getLogger(__name__)
Limit = Annotated[int, Field(ge=1, le=20)]
Question = Annotated[str, Field(min_length=2, max_length=500, description="What to look for, in plain words")]


async def _run(function_name: str, *args: Any) -> tuple[str, Any]:
    def call() -> tuple[str, Any]:
        found = index()
        return found.source, getattr(found, function_name)(*args)

    try:
        return await to_thread.run_sync(call)
    except (
        Exception
    ) as error:  # The Databricks SDK has many error types, and their text can name the workspace.
        logger.exception("Vector search failed")
        raise ToolError(f"Databricks Vector Search couldn't answer ({type(error).__name__}).") from error


async def _search(question: str, limit: int, doc_type: str | None = None) -> dict[str, Any]:
    source, documents = await _run("search", question, doc_type, limit)
    return {"source": source, "documents": documents}


async def _query(sql: str, **parameters: Any) -> list[dict[str, Any]]:
    try:
        return await to_thread.run_sync(lambda: tables.query(sql, **parameters))
    except tables.NotConnected as error:
        raise ToolError(
            "Databricks tables aren't connected. Start mcp_servers/databricks/local.py and set DATABRICKS_MCP_URL."
        ) from error
    except Exception as error:
        logger.exception("Databricks query failed")
        raise ToolError(f"Databricks couldn't answer ({type(error).__name__}).") from error


def _id(asset_id: str | None) -> str | None:
    return asset_id.strip().upper() if asset_id else None


async def search_technical_documents(question: Question, limit: Limit = 5) -> dict[str, Any]:
    """Search all technical documents: manuals, maintenance procedures and guides."""
    return await _search(question, limit)


async def search_manuals(question: Question, limit: Limit = 5) -> dict[str, Any]:
    """Search equipment manuals only, such as for operating limits or maintenance intervals."""
    return await _search(question, limit, doc_type="manual")


async def search_procedures(question: Question, limit: Limit = 5) -> dict[str, Any]:
    """Search maintenance procedures only: the steps, tools and safety checks for a job."""
    return await _search(question, limit, doc_type="procedure")


async def get_document_metadata(
    doc_id: Annotated[str, Field(description="Such as SOP-COMP-001")],
) -> dict[str, Any]:
    """Get a document's title, type, equipment and last update, without its text."""
    source, document = await _run("get", doc_id.strip().upper())
    if document is None:
        raise ToolError("No document has that ID.")
    return {k: v for k, v in document.items() if k not in ("content", "score")} | {"source": source}


async def search_equipment(asset_id: AssetId = None, site: str | None = None) -> list[dict[str, Any]]:
    """List compressors and pumps in the Databricks asset register, those with most active critical alarms first."""
    return await _query(tables.EQUIPMENT, asset_id=_id(asset_id), site=site)


async def get_alarm_events(
    asset_id: AssetId = None,
    status: Literal["ACTIVE", "ACKNOWLEDGED", "CLEARED"] | None = None,
    severity: Literal["CRITICAL", "HIGH", "MEDIUM"] | None = None,
    limit: Annotated[int, Field(ge=1, le=200)] = 20,
) -> list[dict[str, Any]]:
    """List control system alarms, newest first, each with the ID of the procedure to follow.

    Duplicates, and events that name no known machine, are left out.
    """
    return await _query(
        tables.ALARM_EVENTS, asset_id=_id(asset_id), status=status, severity=severity, limit=limit
    )


async def get_equipment_work_orders(
    asset_id: AssetId = None,
    status: Literal["OPEN", "IN_PROGRESS", "CLOSED"] | None = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 20,
) -> list[dict[str, Any]]:
    """List work orders for the machines in the Databricks asset register, newest first."""
    return await _query(tables.WORK_ORDERS, asset_id=_id(asset_id), status=status, limit=limit)
