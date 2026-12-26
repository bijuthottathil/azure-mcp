import json
import re
from datetime import date
from types import SimpleNamespace as Fake

import pytest
from databricks.sdk.service import sql
from fastmcp.exceptions import ToolError

from mcp_servers.digital_twin_databricks import tables, tools
from mcp_servers.digital_twin_databricks.vector_search import COLUMNS, DatabricksIndex, LocalIndex


def test_local_stand_in_finds_and_filters():
    index = LocalIndex()
    assert (
        index.search("Which vibration limit trips the compressor discharge?", "manual", 1)[0]["doc_id"]
        == "M-002"
    )
    assert {d["doc_type"] for d in index.search("bearing", "procedure", 5)} == {"procedure"}
    assert index.search("health score below 60", "guide", 1)[0]["doc_id"] == "G-001"
    assert index.search("zzzz", None, 5) == []


def test_databricks_request_and_answer(monkeypatch):
    asked = {}

    def query_index(**kwargs):
        asked.update(kwargs)
        rows = [
            [doc_id, "t", "C", "Approved", "2 Steps", 1, "text", 0.9]
            for doc_id in ("OPS-MAN-050", "SOP-1", "GUIDE-7")
        ]
        names = [*COLUMNS, "score"]
        return Fake(manifest=Fake(columns=[Fake(name=n) for n in names]), result=Fake(data_array=rows))

    monkeypatch.setattr(
        "databricks.sdk.WorkspaceClient", lambda: Fake(vector_search_indexes=Fake(query_index=query_index))
    )
    index = DatabricksIndex("main.docs.index")
    found = index.search("vibration", "procedure", 3)
    assert [d["doc_id"] for d in found] == ["SOP-1"] and found[0]["content"] == "text"
    assert json.loads(asked["filters_json"]) == {"approval_status": "Approved"}
    assert [d["doc_id"] for d in index.search("health", "guide", 3)] == ["GUIDE-7"]
    assert "section" not in index.get("SOP-1")
    assert json.loads(asked["filters_json"]) == {"approval_status": "Approved", "doc_id": "SOP-1"}


async def test_staff_tools_refuse_an_unknown_site(monkeypatch):
    asked = []
    monkeypatch.setattr(tables, "query", lambda _, **parameters: asked.append(parameters["site"]) or [])
    for tool in (
        tools.search_staff, tools.get_leave_requests, tools.get_shift_roster, tools.find_certified_staff,
        tools.get_expiring_certifications,
    ):  # fmt: skip
        with pytest.raises(ToolError, match="Station Alpha, Station Bravo, Station Charlie"):
            await tool(site="South Station")
        assert asked == []
        for site in ("station bravo", "", None):
            await tool(site=site)
        assert asked == ["Station Bravo", None, None]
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
