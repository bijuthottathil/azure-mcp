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
        ("hr", 7, "digital_twin_get_asset"),
        ("documents", 3, "databricks_search_staff"),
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

        assert {
            a["asset_id"] for a in (await call("digital_twin_search_assets", status="alarm"))["assets"]
        } == {
            "CP-201",
            "GT-401",
        }
        assert len((await call("digital_twin_get_asset", asset_id="tr-201"))["parts"]) == 5
        assert (
            len((await call("digital_twin_get_telemetry", asset_id="GT-101", sensor="speed"))["readings"])
            == 25
        )
        assert (await call("digital_twin_get_asset_health", asset_id="CP-201"))["prediction"]

        with pytest.raises(ToolError):
            await call("digital_twin_get_asset", asset_id={"$ne": None})


@pytest.mark.skipif(not DATABRICKS, reason="The staff tables aren't connected")
async def test_databricks_tables():
    """Through a SQL warehouse, or mcp_servers/digital_twin_databricks/local.py. Uses a little compute."""
    async with gateway("developer") as client:

        async def call(name, **arguments):
            content = (await client.call_tool(f"databricks_{name}", arguments)).structured_content
            return content["result"] if set(content) == {"result"} else content

        assert len(await call("search_staff")) == 60
        assert {
            one["employment_type"] for one in await call("search_staff", employment_type="CONTRACTOR")
        } == {"CONTRACTOR"}
        reports = await call("search_staff", manager="Rahimi")
        assert reports and {one["manager"] for one in reports} == {"Farah Rahimi"}
        due = await call("get_expiring_certifications", days=365)
        assert due and not {"email", "leave_type"} & set(due[0])
        assert "SICK" not in {one["leave_type"] for one in await call("get_leave_requests", limit=100)}
        with pytest.raises(ToolError, match="No certification has that name"):  # Not run as SQL.
            await call("find_certified_staff", certification="' OR 1=1 --")
        assert await call("search_staff", department="' OR 1=1 --") == []


@pytest.mark.skipif(not DATABRICKS, reason="The staff tables aren't connected")
async def test_the_databases_are_connected():
    async with gateway("developer") as client:

        async def call(name, **arguments):
            content = (await client.call_tool(name, arguments)).structured_content
            return content["result"] if set(content) == {"result"} else content

        machine = await call("digital_twin_get_asset", asset_id="CP-201")
        found = await call(
            "databricks_find_repair_staff",
            certifications=machine["repair_certifications"],
            asset_id="CP-201",
            site=machine["site"],
        )
        able = found["may_repair"]
        assert {one["name"] for one in able} == {"Priya Venkatesan", "Mateo Villanueva"}
        assert "Jonas Eriksen" in {one["name"] for one in found["may_not_repair"]}
        assert all(int(one["earlier_jobs_on_asset"]) >= 1 for one in able)
        orders = {one["work_order_id"] for one in await call("databricks_get_work_orders", asset_id="CP-201")}
        events = (await call("digital_twin_get_asset_health", asset_id="CP-201"))["recent_events"]
        assert {one["work_order_id"] for one in events if "work_order_id" in one} <= orders


def ask(question: str, key: str | None = None) -> httpx2.Response:
    headers = {"X-API-Key": key or ENV["AGENTS_API_KEY"]}
    return httpx2.post(AGENTS, json={"question": question}, headers=headers, timeout=60)


def test_agents_need_a_key():
    assert ask("Show cost by month", "wrong").status_code == 401


@pytest.mark.skipif(bool(ENV.get("MODEL")), reason="These answers are for the agents without a model")
def test_agents_work_together():
    reply = ask("What should I do about CP-201?").json()
    assert [step["agent"] for step in reply["steps"]] == ["asset"]
    assert "vibration is" in reply["answer"]
    reply = ask("Find the compressors").json()
    assert [step["agent"] for step in reply["steps"]] == ["asset"] and "CP-101" in reply["answer"]


@pytest.mark.parametrize("selected", [["hr"], ["asset", "documents"]])
def test_only_the_selected_agents_are_asked(selected):
    given = {
        "question": "What is wrong with CP-201, how do we fix it, and who is on call?",
        "agents": selected,
    }
    reply = httpx2.post(AGENTS, headers={"X-API-Key": ENV["AGENTS_API_KEY"]}, json=given, timeout=120)
    assert reply.status_code == 200
    assert {step["agent"] for step in reply.json()["steps"]} <= set(selected)


def test_the_web_page_asks_nothing_without_a_person_or_a_selection():
    page = "http://localhost:8400"
    given = {"question": "Who is on call?", "agents": ["hr"]}
    if httpx2.get(f"{page}/api/me").json()["signIn"]:
        assert httpx2.get(f"{page}/api/agents").status_code == 401
        assert httpx2.post(f"{page}/api/ask", json=given).status_code == 401
    assert httpx2.post(f"{page}/api/ask", json=given | {"agents": []}).status_code == 400
