"""The asset agent. Its data is in MongoDB, which it reaches through the gateway's digital_twin tools."""

import asyncio
import re
from contextlib import suppress
from typing import Any

from fastmcp.exceptions import ToolError

from .gateway_client import Gateway, Needs
from .specialist import Specialist

ASSET_ID = re.compile(r"\b(?:TR|GT|CP)-\d{3}(?:-[A-Z]+)?\b", re.IGNORECASE)
TROUBLE = re.compile(r"\b(?:troubl|alarm|fail|problem|wrong|unhealthy|risk)", re.IGNORECASE)
TYPES = ("gas turbine", "compressor", "bearing", "seal", "train")
SITES = (
    "North Station", "South Station", "East Station", "West Station", "Central Station", "Harbor Station",
)  # fmt: skip


async def repair_needs(text: str, known: Needs) -> Needs:
    """What a repair needs of each machine named in the text, from its own record. Leaves out what can't be found."""
    machines = {match.upper() for match in ASSET_ID.findall(text)} - set(known)
    if not machines:
        return known
    async with Gateway("asset", known) as gateway:
        for machine in sorted(machines):
            with suppress(ToolError):  # Such as a machine that doesn't exist.
                await gateway.call("digital_twin_get_asset", {"asset_id": machine})
        return gateway.needs


async def look_up(gateway: Gateway, asset_id: str) -> dict[str, Any]:
    asset = await gateway.call("digital_twin_get_asset", {"asset_id": asset_id})
    health = await gateway.call("digital_twin_get_asset_health", {"asset_id": asset_id})
    return {"asset": asset, "health": health}


async def scripted(gateway: Gateway, task: str, _: str) -> Any:
    if match := ASSET_ID.search(task):
        return {"assets": [await look_up(gateway, match[0].upper())]}

    text = task.lower()
    arguments: dict[str, Any] = {"limit": 10}
    for key, values in (("type", TYPES), ("site", SITES)):
        if value := next((value for value in values if value.lower() in text), None):
            arguments[key] = value
    if not TROUBLE.search(task):
        return {"found": (await gateway.call("digital_twin_search_assets", arguments))["assets"]}
    alarms = (await gateway.call("digital_twin_search_assets", arguments | {"status": "alarm"}))["assets"]
    return {"assets": await asyncio.gather(*(look_up(gateway, asset["asset_id"]) for asset in alarms[:3]))}


agent = Specialist(
    "asset",
    "You look up turbines, compressors and their parts: readings, health, events, site, and the certifications that a "
    "repair needs. You don't have work orders or people. To find machines in alarm, in trouble or past their limits, search with "
    "status alarm first. Never say that none is in alarm unless all_in_alarm is empty.",
    scripted,
    title="MongoDB agent",
    about="Machines: readings, alarms, health and events",
)
