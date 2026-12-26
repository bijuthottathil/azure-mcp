import asyncio
import re
from typing import Any

from .gateway_client import Gateway
from .specialist import Specialist

ASSET_ID = re.compile(r"\b(?:TR|GT|CP)-\d{3}(?:-[A-Z]+)?\b", re.IGNORECASE)
REGISTER_ID = re.compile(r"\b(?:K-\d|P-[1-9])\d{2}\b", re.IGNORECASE)  # Machines that are in Databricks.
TROUBLE = re.compile(r"\b(?:troubl|alarm|fail|problem|wrong|unhealthy|risk)", re.IGNORECASE)
TYPES = ("gas turbine", "compressor", "bearing", "seal", "train")
SITES = ("North Station", "South Station")


async def look_up(gateway: Gateway, asset_id: str) -> dict[str, Any]:
    asset = await gateway.call("digital_twin_get_asset", {"asset_id": asset_id})
    health = await gateway.call("digital_twin_get_asset_health", {"asset_id": asset_id})
    orders = await gateway.call("postgres_get_work_orders", {"asset_id": asset_id, "limit": 5})
    return {"asset": asset, "health": health, "work_orders": orders}


async def scripted(gateway: Gateway, task: str, _: str) -> Any:
    if match := ASSET_ID.search(task):
        return {"assets": [await look_up(gateway, match[0].upper())]}

    if match := REGISTER_ID.search(task):
        one = {"asset_id": match[0].upper()}
        return {
            "equipment": await gateway.call("databricks_search_equipment", one),
            "alarms": await gateway.call(
                "databricks_get_alarm_events", one | {"status": "ACTIVE", "limit": 5}
            ),
            "work_orders": await gateway.call("databricks_get_equipment_work_orders", one | {"limit": 5}),
        }

    text = task.lower()
    arguments: dict[str, Any] = {"limit": 10}
    for key, values in (("type", TYPES), ("site", SITES)):
        if value := next((value for value in values if value.lower() in text), None):
            arguments[key] = value
    if not TROUBLE.search(task):
        return {"found": await gateway.call("digital_twin_search_assets", arguments)}
    alarms = await gateway.call("digital_twin_search_assets", arguments | {"status": "alarm"})
    return {"assets": await asyncio.gather(*(look_up(gateway, asset["asset_id"]) for asset in alarms[:3]))}


agent = Specialist(
    "asset",
    "You look up turbines, compressors and their parts: readings, health, events, work orders and spares.",
    scripted,
)
