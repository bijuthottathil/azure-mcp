"""The running containers: real MongoDB behind the gateway, and the agents in front of it."""

from pathlib import Path

import httpx2
import pytest
from dotenv import dotenv_values
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError

pytestmark = pytest.mark.stack
ENV = dotenv_values(Path(__file__).parent.parent / ".env")
DATABRICKS = bool(ENV.get("DATABRICKS_MCP_URL") or ENV.get("DATABRICKS_WAREHOUSE_ID"))
GATEWAY, AGENTS = "http://127.0.0.1:8200/mcp", "http://127.0.0.1:8300/ask"


def gateway(agent: str) -> Client:
    return Client(StreamableHttpTransport(GATEWAY, auth=ENV[f"GATEWAY_TOKEN_{agent.upper()}"]))


@pytest.mark.parametrize(
    ("agent", "count", "refused"),
    [
        ("asset", 4, "databricks_search_staff"),
        ("knowledge", 5, "digital_twin_get_asset"),
        ("hr", 5, "digital_twin_get_asset"),
        ("developer", 14, "digital_twin_drop_everything"),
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
        assert (await call("digital_twin_get_asset_health", asset_id="CP-201"))["prediction"]
        assert (await call("databricks_search_manuals", question="vibration limit"))["documents"]

        with pytest.raises(ToolError):
            await call("digital_twin_get_asset", asset_id={"$ne": None})


@pytest.mark.skipif(not DATABRICKS, reason="The staff tables aren't connected")
async def test_databricks_tables():
    """Through a SQL warehouse, or mcp_servers/digital_twin_databricks/local.py. Uses a little compute."""
    async with gateway("developer") as client:

        async def call(name, **arguments):
            content = (await client.call_tool(f"databricks_{name}", arguments)).structured_content
            return content["result"] if set(content) == {"result"} else content

        assert len(await call("search_staff")) == 24
        assert {
            one["employment_type"] for one in await call("search_staff", employment_type="CONTRACTOR")
        } == {"CONTRACTOR"}
        reports = await call("search_staff", manager="Solberg")
        assert reports and {one["manager"] for one in reports} == {"Ingrid Solberg"}
        due = await call("get_expiring_certifications", days=365)
        assert due and not {"email", "leave_type"} & set(due[0])
        assert "SICK" not in {one["leave_type"] for one in await call("get_leave_requests", limit=100)}
        with pytest.raises(ToolError, match="No certification has that name"):  # Not run as SQL.
            await call("find_certified_staff", certification="' OR 1=1 --")
        assert await call("search_staff", department="' OR 1=1 --") == []

        found = await call("search_procedures", question="high discharge temperature", limit=20)
        assert found["documents"]


def ask(question: str, key: str | None = None) -> httpx2.Response:
    headers = {"X-API-Key": key or ENV["AGENTS_API_KEY"]}
    return httpx2.post(AGENTS, json={"question": question}, headers=headers, timeout=60)


def test_agents_need_a_key():
    assert ask("Show cost by month", "wrong").status_code == 401


@pytest.mark.skipif(bool(ENV.get("MODEL")), reason="These answers are for the agents without a model")
def test_agents_work_together():
    reply = ask("What should I do about CP-201?").json()
    assert [step["agent"] for step in reply["steps"]] == ["asset", "knowledge"]
    assert "vibration is" in reply["answer"]
    if not ENV.get("DATABRICKS_VECTOR_INDEX"):
        assert "P-002" in reply["answer"]
    reply = ask("Find the compressors").json()
    assert [step["agent"] for step in reply["steps"]] == ["asset"] and "CP-101" in reply["answer"]
