import re
from datetime import date
from types import SimpleNamespace as Fake

import pytest
from databricks.sdk.service import sql
from fastmcp.exceptions import ToolError

from mcp_servers.digital_twin_databricks import tables, tools


async def test_staff_tools_refuse_an_unknown_site(monkeypatch):
    asked = []
    monkeypatch.setattr(tables, "query", lambda _, **parameters: asked.append(parameters["site"]) or [])
    for tool in (
        tools.search_staff, tools.get_leave_requests, tools.get_shift_roster, tools.find_certified_staff,
        tools.get_expiring_certifications, tools.get_work_orders,
    ):  # fmt: skip
        with pytest.raises(ToolError, match="North Station, South Station, East Station, West Station"):
            await tool(site="Station Alpha")
        assert asked == []
        for site in ("south station", "", None):
            await tool(site=site)
        assert asked == ["South Station", None, None]
        asked.clear()


async def test_staff_by_manager_and_kind(monkeypatch):
    asked = {}
    monkeypatch.setattr(tables, "query", lambda sql, **parameters: asked.update(sql=sql, **parameters) or [])
    await tools.search_staff(manager="Solberg", employment_type="CONTRACTOR")
    assert (asked["manager"], asked["employment_type"]) == ("Solberg", "CONTRACTOR")
    assert set(re.findall(r":(\w+)", asked.pop("sql"))) == set(asked)


async def test_an_unknown_certification_is_not_an_empty_answer(monkeypatch):
    names = [{"name": "Lockout Tagout"}, {"name": "Rotating Equipment Maintenance"}]
    monkeypatch.setattr(tables, "query", lambda sql, **_: names if sql == tables.CERTIFICATION_NAMES else [])
    with pytest.raises(ToolError, match="Lockout Tagout, Rotating Equipment Maintenance"):
        await tools.find_certified_staff(certification="compressor CP-201 repair")
    assert await tools.find_certified_staff(certification="lockout") == []  # Real, but nobody has it.
    assert await tools.find_certified_staff() == []


async def test_repair_staff_need_every_certification(monkeypatch):
    asked = {}

    def query(sql, **parameters):
        if sql == tables.CERTIFICATION_NAMES:
            return [{"name": "Lockout Tagout"}, {"name": "Rotating Equipment Maintenance"}]
        if sql == tables.HELD:
            assert set(re.findall(r":(\w+)", sql)) == set(parameters)
            return held
        asked.update(sql=sql, **parameters)
        return [{"employee_id": "E-1", "name": "Able"}]

    def has(employee_id, name, certification, expiry_date):
        return {"employee_id": employee_id, "name": name, "site": "South Station",
                "certification": certification, "expiry_date": expiry_date}  # fmt: skip

    rotating, lockout = "Rotating Equipment Maintenance", "Lockout Tagout"
    held = [
        has("E-1", "Able", rotating, "2027-06-01"), has("E-1", "Able", lockout, "2027-06-01"),
        has("E-2", "Expired", rotating, "2026-12-27"), has("E-2", "Expired", rotating, "2024-12-27"),
        has("E-2", "Expired", lockout, "2026-12-28"),
        has("E-3", "Half", lockout, "2027-06-01"),
    ]  # fmt: skip

    monkeypatch.setattr(tables, "query", query)
    both = ["Rotating Equipment Maintenance", "lockout tagout ", "Lockout Tagout"]
    found = await tools.find_repair_staff(
        both, asset_id="CP-201", site="south station", on_date=date(2026, 12, 28)
    )
    assert [one["name"] for one in found["may_repair"]] == ["Able"]
    assert [(one["name"], one["expired"], one["never_had"]) for one in found["may_not_repair"]] == [
        ("Expired", [f"{rotating}, on 2026-12-27"], []),  # The last valid day is the expiry date itself.
        ("Half", [], [rotating]),
    ]
    assert (
        asked["certifications"] == "lockout tagout|rotating equipment maintenance" and asked["how_many"] == 2
    )
    assert asked["site"] == "South Station"
    assert set(re.findall(r":(\w+)", asked.pop("sql"))) == set(asked)
    with pytest.raises(ToolError, match="No certification has that name"):
        await tools.find_repair_staff(["Lockout Tagout", "Welding"])


@pytest.fixture
def warehouse(monkeypatch):
    """A SQL warehouse that gives the answer put in `answers`, and keeps what it was asked."""
    fake = Fake(asked=[], answers=[], chunks={})
    fake.execute_statement = lambda **request: fake.asked.append(request) or fake.answers.pop(0)
    fake.get_statement_result_chunk = lambda _, number: fake.chunks[number]
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", "w1")
    monkeypatch.setattr(tables, "_client", lambda: Fake(statement_execution=fake))
    return fake


def answer(state, rows=(), next_chunk=None):
    columns = [sql.ColumnInfo(name="name", type_name=sql.ColumnInfoTypeName.STRING),
               sql.ColumnInfo(name="on_call", type_name=sql.ColumnInfoTypeName.BOOLEAN)]  # fmt: skip
    return sql.StatementResponse(
        statement_id="s1",
        status=sql.StatementStatus(state=state, error=sql.ServiceError(message="secret table name")),
        manifest=sql.ResultManifest(schema=sql.ResultSchema(columns=columns)),
        result=sql.ResultData(data_array=list(rows), next_chunk_index=next_chunk),
    )


async def test_staff_from_a_sql_warehouse(warehouse):
    warehouse.answers = [
        answer(sql.StatementState.SUCCEEDED, [["L. Nguyen", "true"], ["M. Garcia", "false"]], 1)
    ]
    warehouse.chunks = {1: sql.ResultData(data_array=[["Paul Lindqvist", None]])}
    found = await tools.get_shift_roster(start=date(2026, 12, 26), on_call=True, name="' OR 1=1 --")
    assert found == [
        {"name": "L. Nguyen", "on_call": True},
        {"name": "M. Garcia", "on_call": False},
        {"name": "Paul Lindqvist", "on_call": None},
    ]
    request = warehouse.asked[0]
    assert request["warehouse_id"] == "w1" and "OR 1=1" not in request["statement"]
    sent = {one.name: (one.value, one.type) for one in request["parameters"]}
    assert sent["start"] == ("2026-12-26", "STRING") and sent["days"] == ("1", "INT")
    assert sent["on_call"] == ("true", "BOOLEAN") and sent["site"] == (None, None)
    assert sent["name"] == ("' OR 1=1 --", "STRING")
    assert set(re.findall(r":(\w+)", request["statement"])) == set(sent)


async def test_a_sql_warehouse_that_does_not_answer(warehouse):
    warehouse.answers = [answer(sql.StatementState.CANCELED), answer(sql.StatementState.FAILED)]
    with pytest.raises(ToolError, match="still starting"):
        await tools.search_staff()
    with pytest.raises(ToolError, match="couldn't answer") as error:
        await tools.search_staff()
    assert "secret" not in str(error.value)
