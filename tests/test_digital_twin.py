"""The digital twin. The database test needs an empty MongoDB: set DIGITAL_TWIN_TEST_URI to run it."""

import os
from datetime import UTC, datetime

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from pymongo import MongoClient

from mcp_servers.digital_twin_mongodb import config, tools
from mcp_servers.digital_twin_mongodb.server import server
from scripts.seed_digital_twin import FAILING, make_data, seed

NOW = datetime(2026, 12, 25, 10, 30, tzinfo=UTC)
TEST_URI = os.environ.get("DIGITAL_TWIN_TEST_URI")


def test_made_up_data_fits_together():
    data = make_data(NOW)
    ids = {a["asset_id"] for a in data["assets"]}
    assert len(ids) == len(data["assets"])
    assert all(a["parent_id"] is None or a["parent_id"] in ids for a in data["assets"])
    assert {e["asset_id"] for e in data["events"] + data["predictions"]} <= ids
    assert {e["asset_id"] for e in data["events"] if e["type"] == "alarm"} == {FAILING}
    assert data == make_data(NOW)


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
    data = make_data(NOW)
    with MongoClient(TEST_URI) as admin:
        assert seed(admin[name], data)
        assert not seed(admin[name], data)
        assert admin[name].telemetry.count_documents({}) == len(data["telemetry"])
    async with Client(server) as client:

        async def call(tool, **arguments):
            content = (await client.call_tool(tool, arguments)).structured_content
            return content["result"] if set(content) == {"result"} else content

        assert len(await call("search_assets", type="Compressor")) == 2
        assert [a["asset_id"] for a in await call("search_assets", status="alarm")] == [FAILING]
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
