"""The running containers: real MongoDB and PostgreSQL behind the gateway, and the agents in front of it."""

from pathlib import Path

import httpx2
import pytest
from dotenv import dotenv_values
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError

pytestmark = pytest.mark.stack
ENV = dotenv_values(Path(__file__).parent.parent / ".env")
DATABRICKS = bool(ENV.get("DATABRICKS_MCP_URL"))  # Otherwise the sample documents answer.
GATEWAY, AGENTS = "http://127.0.0.1:8200/mcp", "http://127.0.0.1:8300/ask"


def gateway(agent: str) -> Client:
    return Client(StreamableHttpTransport(GATEWAY, auth=ENV[f"GATEWAY_TOKEN_{agent.upper()}"]))


@pytest.mark.parametrize(
    ("agent", "count", "refused"),
    [
        ("asset", 10, "postgres_get_maintenance_costs"),
        ("knowledge", 4, "digital_twin_get_asset"),
        ("analytics", 3, "postgres_get_work_orders"),
        ("developer", 15, "digital_twin_drop_everything"),
    ],
)
async def test_each_agent_gets_only_its_tools(agent, count, refused):
    async with gateway(agent) as client:
        names = {tool.name for tool in await client.list_tools()}
        assert len(names) == count and refused not in names
        with pytest.raises(ToolError, match="has no tool"):
            await client.call_tool(refused, {})


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}])
def test_no_entry_without_a_token(headers):
    assert httpx2.post(GATEWAY, headers=headers, json={}).status_code == 401


async def test_tools_reach_the_databases():
    async with gateway("developer") as client:

        async def call(name, **arguments):
            content = (await client.call_tool(name, arguments)).structured_content
            return content["result"] if set(content) == {"result"} else content

        assert {a["asset_id"] for a in await call("digital_twin_search_assets", status="alarm")} == {"CP-201"}
        assert len((await call("digital_twin_get_asset", asset_id="tr-201"))["parts"]) == 5
        assert (
            len((await call("digital_twin_get_telemetry", asset_id="GT-101", sensor="speed"))["readings"])
            == 25
        )
        life = (await call("digital_twin_get_asset_health", asset_id="CP-201"))["prediction"][
            "remaining_life_days"
        ]

        order = (await call("postgres_get_work_orders", asset_id="cp-201", status="waiting for parts"))[0]
        assert order["asset_id"] == "CP-201-BRG"
        part = (await call("postgres_get_work_order_details", work_order_id=order["work_order_id"]))["parts"][
            0
        ]
        assert part["in_stock"] == 0 and part["lead_time_days"] > life
        assert part["part_number"] in {
            p["part_number"] for p in await call("postgres_search_spare_parts", low_stock_only=True)
        }
        totals = set()
        for group_by in ("asset", "site", "type", "month"):
            rows = await call("postgres_get_maintenance_costs", group_by=group_by)
            assert sum(row["work_orders"] for row in rows) == 24
            totals.add(round(sum(row["total_cost"] for row in rows), 2))
        assert len(totals) == 1
        assert await call("postgres_get_work_orders", start="2100-01-01") == []
        assert (await call("databricks_search_manuals", question="vibration limit"))["documents"]

        assert await call("postgres_get_work_orders", asset_id="' OR 1=1 --") == []
        with pytest.raises(ToolError):
            await call("digital_twin_get_asset", asset_id={"$ne": None})


@pytest.mark.skipif(not DATABRICKS, reason="DATABRICKS_MCP_URL isn't set")
async def test_databricks_with_the_profile():
    """Needs mcp_servers/databricks/local.py running. Uses a little serverless compute."""
    async with gateway("developer") as client:

        async def call(name, **arguments):
            content = (await client.call_tool(f"databricks_{name}", arguments)).structured_content
            return content["result"] if set(content) == {"result"} else content

        machines = {m["asset_id"]: m for m in await call("search_equipment")}
        assert "K-101" in machines
        events = await call("get_alarm_events", limit=200)
        assert len({e["event_id"] for e in events}) == len(events)
        assert {e["asset_id"] for e in events} <= set(machines)
        assert {e["severity"] for e in events} <= {"CRITICAL", "HIGH", "MEDIUM", "LOW"}
        assert all(w["status"] == "OPEN" for w in await call("get_equipment_work_orders", status="OPEN"))
        assert await call("get_alarm_events", asset_id="' OR 1=1 --") == []

        found = await call("search_procedures", question="high discharge temperature", limit=20)
        assert found["source"] == "databricks" and found["documents"]
        assert {d["approval_status"] for d in found["documents"]} == {"Approved"}
        assert (await call("get_document_metadata", doc_id="sop-comp-002"))["revision"] == "B"


def ask(question: str, key: str | None = None) -> httpx2.Response:
    headers = {"X-API-Key": key or ENV["AGENTS_API_KEY"]}
    return httpx2.post(AGENTS, json={"question": question}, headers=headers, timeout=60)


def test_agents_need_a_key():
    assert ask("Show cost by month", "wrong").status_code == 401


@pytest.mark.skipif(bool(ENV.get("MODEL")), reason="These answers are for the agents without a model")
def test_agents_work_together():
    reply = ask("What should I do about CP-201?").json()
    assert [step["agent"] for step in reply["steps"]] == ["asset", "knowledge"]
    assert "waiting for parts" in reply["answer"]
    assert ("SOP-COMP-001" if DATABRICKS else "P-002") in reply["answer"]
    reply = ask("Find the compressors and show maintenance cost by site").json()
    assert {step["agent"] for step in reply["steps"]} == {"asset", "analytics"}
    assert "CP-101" in reply["answer"] and "South Station" in reply["answer"]
