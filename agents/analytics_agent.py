from typing import Any

from .gateway_client import Gateway
from .specialist import Specialist

GROUPS = {"site": "site", "station": "site", "month": "month", "type": "type", "kind": "type"}


async def scripted(gateway: Gateway, task: str, _: str) -> Any:
    text = task.lower()
    if "spare" in text or "stock" in text:
        low = any(word in text for word in ("low", "reorder", "out of", "short"))
        return {"spare parts": await gateway.call("postgres_search_spare_parts", {"low_stock_only": low})}
    group_by = next((group for word, group in GROUPS.items() if word in text), "asset")
    costs = await gateway.call("postgres_get_maintenance_costs", {"group_by": group_by})
    return {f"maintenance cost by {group_by}": costs}


agent = Specialist(
    "analytics", "You report on maintenance costs and trends, and on spare part stock as a whole.", scripted
)
