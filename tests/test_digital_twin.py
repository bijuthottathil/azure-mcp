"""The digital twin. The database test needs an empty MongoDB: set DIGITAL_TWIN_TEST_URI to run it."""

import os
from datetime import UTC, date, datetime, timedelta

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from pymongo import MongoClient

from mcp_servers.digital_twin_databricks import tools as tools_databricks
from mcp_servers.digital_twin_mongodb import config, tools
from mcp_servers.digital_twin_mongodb.server import server
from scripts.seed_data import FAILING, make_data, make_machines, seed

NOW = datetime(2026, 12, 25, 10, 30, tzinfo=UTC)
TODAY = date(2026, 12, 25)
TEST_URI = os.environ.get("DIGITAL_TWIN_TEST_URI")


def test_made_up_data_fits_together():
    data = make_machines(NOW)
    ids = {a["asset_id"] for a in data["assets"]}
    assert len(ids) == len(data["assets"])
    assert all(a["parent_id"] is None or a["parent_id"] in ids for a in data["assets"])
    assert {e["asset_id"] for e in data["events"] + data["predictions"]} <= ids
    assert {e["asset_id"] for e in data["events"] if e["type"] == "alarm"} == {FAILING, "GT-401"}
    assert data == make_machines(NOW)


def test_the_two_databases_fit_together():
    both = make_data(NOW, TODAY)
    machines, staff = both["mongodb"], both["databricks"]
    site_of = {a["asset_id"]: a["site"] for a in machines["assets"]}
    people = {e["employee_id"]: e for e in staff["employees"]}
    assert len({e["last_name"] for e in people.values()}) == len(
        people
    )  # The answer tests look for last names.
    assert set(site_of.values()) == {e["site"] for e in people.values()} == set(tools_databricks.SITES)
    for table in ("certifications", "leave_requests", "shifts"):
        assert {row["employee_id"] for row in staff[table]} <= set(people)
    orders = {o["work_order_id"]: o for o in staff["work_orders"]}
    assert len(orders) == len(staff["work_orders"])
    assert all(site_of[o["asset_id"]] == o["site"] for o in orders.values())
    for event in machines["events"]:
        if "work_order_id" in event:
            order = orders[event["work_order_id"]]
            assert (order["asset_id"], order["opened_on"]) == (event["asset_id"], event["ts"].date())
    held = {(c["employee_id"], c["name"]) for c in staff["certifications"] if c["expiry_date"] >= TODAY}
    for machine in machines["assets"]:
        if needed := machine.get("repair_certifications"):
            able = [e for e in people if all((e, name) in held for name in needed)]
            here = sum(people[e]["site"] == machine["site"] for e in able)
            assert here == (1 if machine["asset_id"] == "GT-401" else 2)


def test_the_roster_makes_sense():
    staff = make_data(NOW, TODAY)["databricks"]
    away = {
        (one["employee_id"], one["start_date"] + timedelta(days=n))
        for one in staff["leave_requests"]
        if one["status"] == "APPROVED"
        for n in range((one["end_date"] - one["start_date"]).days + 1)
    }
    worked = [(s["employee_id"], s["shift_date"]) for s in staff["shifts"]]
    assert len(set(worked)) == len(worked) and not set(worked) & away
    on_call = [(s["site"], s["shift_date"]) for s in staff["shifts"] if s["on_call"]]
    days = {day for _, day in on_call}
    assert len(on_call) == len(set(on_call)) == len(tools_databricks.SITES) * len(days) and TODAY in days


async def test_says_so_when_not_set_up(monkeypatch):
    monkeypatch.setattr(config, "URI", "")
    tools.database.cache_clear()
    async with Client(server) as client:
        with pytest.raises(ToolError, match="DIGITAL_TWIN_MONGODB_URI"):
            await client.call_tool("search_assets", {})


@pytest.mark.skipif(not TEST_URI, reason="DIGITAL_TWIN_TEST_URI isn't set")
async def test_tools_read_what_was_seeded(monkeypatch):
    name = "digital_twin_test"
    monkeypatch.setattr(config, "URI", TEST_URI)
    monkeypatch.setattr(config, "DATABASE", name)
    tools.database.cache_clear()
    data = make_machines(NOW)
    with MongoClient(TEST_URI) as admin:
        assert seed(admin[name], data)
        assert not seed(admin[name], data)
        assert seed(admin[name], data, replace=True)
        assert admin[name].telemetry.count_documents({}) == len(data["telemetry"])
    async with Client(server) as client:

        async def call(tool, **arguments):
            content = (await client.call_tool(tool, arguments)).structured_content
            return content["result"] if set(content) == {"result"} else content

        assert len((await call("search_assets", type="Compressor"))["assets"]) == 6
        for status in ("alarm", "running"):  # Also when the search itself leaves them out.
            found = await call("search_assets", status=status)
            assert [a["asset_id"] for a in found["all_in_alarm"]] == [FAILING, "GT-401"]
            assert ([a["asset_id"] for a in found["assets"]] == [FAILING, "GT-401"]) == (status == "alarm")
        assert len((await call("get_asset", asset_id="tr-201"))["parts"]) == 5

        day = await call("get_telemetry", asset_id=FAILING, sensor="vibration")
        assert len(day["readings"]) == 25 and not day["truncated"]
        assert day["readings"][-1]["average"] > 7 > day["readings"][0]["average"]
        week = await call("get_telemetry", asset_id=FAILING, start="2026-12-18T00:00:00")
        assert len(week["readings"]) == 500 and week["truncated"]
        days = await call("get_telemetry", asset_id=FAILING, start="2026-12-18T00:00:00Z", interval="day")
        assert len(days["readings"]) == 32

        bad = await call("get_asset_health", asset_id=FAILING)
        assert {s["sensor"] for s in bad["over_limit"]} == {"vibration", "bearing_temp"}
        assert bad["prediction"]["health_score"] < 50 and bad["recent_events"][0]["type"] == "alarm"
        good = await call("get_asset_health", asset_id="GT-101")
        assert good["over_limit"] == [] and good["prediction"]["health_score"] > 90
        with pytest.raises(ToolError, match="No asset"):
            await call("get_asset", asset_id="NOPE")
