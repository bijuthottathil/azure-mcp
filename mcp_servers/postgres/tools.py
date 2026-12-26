"""Work orders, spare parts and maintenance costs, kept in PostgreSQL."""

import asyncio
import os
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

import psycopg
from fastmcp.exceptions import ToolError
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool, PoolTimeout
from pydantic import Field

from . import queries

_pool: AsyncConnectionPool | None = None
_opening = asyncio.Lock()


async def pool() -> AsyncConnectionPool:
    global _pool
    async with _opening:
        if _pool is None:
            url = os.environ.get("POSTGRES_URL")
            if not url:
                raise ToolError("PostgreSQL isn't set up. Set POSTGRES_URL for the gateway.")
            new = AsyncConnectionPool(
                url,
                min_size=0,  # Hold no connection while nobody asks anything.
                max_size=5,
                timeout=10,
                open=False,
                check=AsyncConnectionPool.check_connection,
                # The database role is read-only too. This is a second lock on the same door.
                kwargs={
                    "row_factory": dict_row,
                    "options": "-c default_transaction_read_only=on -c statement_timeout=10000",
                },
            )
            await new.open()
            _pool = new
    return _pool


async def fetch(sql: str, **parameters: Any) -> list[dict[str, Any]]:
    try:
        async with (await pool()).connection() as connection:
            rows = await (await connection.execute(sql, parameters)).fetchall()
    except (psycopg.Error, PoolTimeout) as error:
        raise ToolError(f"PostgreSQL couldn't answer ({type(error).__name__}).") from error
    return [{k: float(v) if isinstance(v, Decimal) else v for k, v in row.items()} for row in rows]


async def get_work_orders(
    asset_id: Annotated[
        str | None, Field(description="Such as CP-201. Includes the parts below that machine.")
    ] = None,
    status: Literal["open", "waiting for parts", "closed"] | None = None,
    start: date | None = None,
    end: date | None = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 20,
) -> list[dict[str, Any]]:
    """List maintenance work orders, newest first, optionally for an asset, a status or a period."""
    asset_id = asset_id.strip().upper() if asset_id else None
    return await fetch(
        queries.WORK_ORDERS, asset_id=asset_id, status=status, start=start, end=end, limit=limit
    )


async def get_work_order_details(
    work_order_id: Annotated[str, Field(description="Such as WO-5001")],
) -> dict[str, Any]:
    """Get one work order with its labor, and the spare parts it needs or used, with their stock."""
    work_order_id = work_order_id.strip().upper()
    found = await fetch(queries.WORK_ORDER, work_order_id=work_order_id)
    if not found:
        raise ToolError("No work order has that ID.")
    return found[0] | {"parts": await fetch(queries.WORK_ORDER_PARTS, work_order_id=work_order_id)}


async def search_spare_parts(
    name: Annotated[str | None, Field(description="Part of the name, such as bearing")] = None,
    fits: Annotated[str | None, Field(description="gas turbine or compressor")] = None,
    low_stock_only: bool = False,
) -> list[dict[str, Any]]:
    """Find spare parts with their stock, reorder level, cost and lead time."""
    return await fetch(queries.SPARE_PARTS, name=name, fits=fits, low_stock_only=low_stock_only)


async def get_maintenance_costs(
    group_by: Literal["asset", "site", "type", "month"] = "asset",
    start: date | None = None,
    end: date | None = None,
) -> list[dict[str, Any]]:
    """Total labor and parts cost of closed work orders, grouped one way, optionally for a period."""
    return await fetch(queries.MAINTENANCE_COSTS[group_by], start=start, end=end)
