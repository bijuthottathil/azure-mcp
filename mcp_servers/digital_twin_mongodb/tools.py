"""Machines, their sensor readings, events and predicted health, kept in MongoDB."""

from datetime import UTC, datetime, timedelta
from functools import cache, wraps
from typing import Annotated, Any, Literal

from fastmcp.exceptions import ToolError
from pydantic import Field
from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from . import config

NO_ID = {"_id": 0}
ANY_CASE = {"locale": "en", "strength": 2}
MAX_ROWS = 500
AssetId = Annotated[str, Field(description="Such as GT-101")]


@cache
def database() -> AsyncDatabase:
    if not config.URI:
        raise ToolError("The digital twin isn't set up. Set DIGITAL_TWIN_MONGODB_URI for the gateway.")
    client = AsyncMongoClient(
        config.URI, serverSelectionTimeoutMS=config.TIMEOUT_MS, appname="mcp-gateway", tz_aware=True
    )
    return client[config.DATABASE]


def explain_errors(function):
    """Tell the agent that MongoDB failed, without passing on the driver's message."""

    @wraps(function)
    async def wrapper(*args, **kwargs):
        try:
            return await function(*args, **kwargs)
        except PyMongoError as error:
            raise ToolError(f"MongoDB couldn't answer ({type(error).__name__}).") from error

    return wrapper


def utc(moment: datetime) -> datetime:
    """Times without a zone are taken as UTC."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


async def find_asset(asset_id: str) -> dict[str, Any]:
    asset = await database().assets.find_one({"asset_id": asset_id.strip().upper()}, NO_ID)
    if asset is None:
        raise ToolError("No asset has that ID.")
    return asset


@explain_errors
async def search_assets(
    type: Literal["train", "gas turbine", "compressor", "bearing", "seal"] | None = None,
    site: str | None = None,
    status: Annotated[
        Literal["running", "alarm", "stopped"] | None,
        Field(description="To find the machines in alarm, for example"),
    ] = None,
    limit: Annotated[int, Field(ge=1, le=200)] = 100,
) -> dict[str, Any]:
    """Find machines and parts by type, site or status. For the machines in alarm, set status to alarm.

    all_in_alarm always has everything in alarm at every site, whatever was searched for.
    """
    filters = {"type": type, "site": site, "status": status}
    query = {key: value for key, value in filters.items() if value is not None}
    cursor = database().assets.find(query, NO_ID).collation(ANY_CASE).sort("asset_id", 1).limit(limit)
    # So that a search that leaves them out can't look as if nothing is in alarm.
    fields = NO_ID | {"asset_id": 1, "name": 1, "type": 1, "site": 1}
    in_alarm = database().assets.find({"status": "alarm"}, fields).sort("asset_id", 1).limit(MAX_ROWS)
    return {"assets": await cursor.to_list(), "all_in_alarm": await in_alarm.to_list()}


@explain_errors
async def get_asset(asset_id: AssetId) -> dict[str, Any]:
    """Get one asset with its site, design limits and latest readings, the certifications a repair needs, and every part below it."""
    asset = await find_asset(asset_id)
    pipeline = [
        {"$match": {"asset_id": asset["asset_id"]}},
        {
            "$graphLookup": {
                "from": "assets",
                "startWith": "$asset_id",
                "connectFromField": "asset_id",
                "connectToField": "parent_id",
                "as": "parts",
                "maxDepth": 10,
            }
        },
        {"$unwind": "$parts"},
        {"$replaceRoot": {"newRoot": "$parts"}},
        {"$project": NO_ID | {"asset_id": 1, "parent_id": 1, "name": 1, "type": 1, "status": 1}},
        {"$sort": {"asset_id": 1}},
    ]
    parts = await (await database().assets.aggregate(pipeline)).to_list()
    return asset | {"parts": parts}


@explain_errors
async def get_telemetry(
    asset_id: AssetId,
    sensor: Annotated[str | None, Field(description="Such as vibration. Leave out for all sensors.")] = None,
    start: datetime | None = None,
    end: datetime | None = None,
    interval: Literal["minute", "hour", "day"] = "hour",
) -> dict[str, Any]:
    """Get an asset's sensor readings, averaged by interval, oldest first.

    Without start, covers the 24 hours before end. Without end, ends at the asset's newest reading.
    """
    asset = await find_asset(asset_id)
    match: dict[str, Any] = {"meta.asset_id": asset["asset_id"]}
    if sensor is not None:
        wanted, known = sensor.strip().lower().replace(" ", "_"), list(asset.get("design_limits", {}))
        if wanted not in known:
            raise ToolError(
                f"{asset['asset_id']} has no sensor with that name. It has: {', '.join(known) or 'none'}."
            )
        match["meta.sensor"] = wanted
    if end is None:
        newest = await database().telemetry.find_one(match, {"ts": 1}, sort=[("ts", -1)])
        if newest is None:
            return {"asset_id": asset["asset_id"], "readings": [], "truncated": False}
        end = newest["ts"]
    end = utc(end)
    start = utc(start) if start else end - timedelta(hours=24)
    if start > end:
        raise ToolError("start must be before end.")
    pipeline = [
        {"$match": match | {"ts": {"$gte": start, "$lte": end}}},
        {
            "$group": {
                "_id": {"ts": {"$dateTrunc": {"date": "$ts", "unit": interval}}, "sensor": "$meta.sensor"},
                "unit": {"$first": "$unit"},
                "average": {"$avg": "$value"},
                "min": {"$min": "$value"},
                "max": {"$max": "$value"},
            }
        },
        {"$sort": {"_id.ts": 1, "_id.sensor": 1}},
        {"$limit": MAX_ROWS + 1},
        {
            "$project": {
                "_id": 0,
                "ts": "$_id.ts",
                "sensor": "$_id.sensor",
                "unit": 1,
                "average": {"$round": ["$average", 2]},
                "min": 1,
                "max": 1,
            }
        },
    ]
    rows = await (await database().telemetry.aggregate(pipeline)).to_list()
    return {
        "asset_id": asset["asset_id"],
        "start": start,
        "end": end,
        "interval": interval,
        "readings": rows[:MAX_ROWS],
        "truncated": len(rows) > MAX_ROWS,  # Ask for a shorter period or a longer interval.
    }


@explain_errors
async def get_asset_health(asset_id: AssetId) -> dict[str, Any]:
    """Get an asset's newest health prediction, the sensors past their limits, and its last 10 events."""
    asset = await find_asset(asset_id)
    newest_first = [("ts", -1)]
    of_asset = {"asset_id": asset["asset_id"]}
    prediction = await database().predictions.find_one(of_asset, NO_ID, sort=newest_first)
    events = await database().events.find(of_asset, NO_ID).sort(newest_first).limit(10).to_list()
    readings = asset.get("current_state", {})
    over = []
    for sensor, limit in asset.get("design_limits", {}).items():
        value = readings.get(sensor)
        if value is not None and value >= limit["alarm"]:
            over.append({"sensor": sensor, "value": value, **limit})
    return {
        "asset_id": asset["asset_id"],
        "name": asset["name"],
        "status": asset["status"],
        "prediction": prediction,
        "over_limit": over,
        "recent_events": events,
    }
