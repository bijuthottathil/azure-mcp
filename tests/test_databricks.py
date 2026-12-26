import json
from types import SimpleNamespace as Fake

from mcp_servers.databricks.vector_search import COLUMNS, DatabricksIndex, LocalIndex


def test_local_stand_in_finds_and_filters():
    index = LocalIndex()
    assert (
        index.search("Which vibration limit trips the compressor discharge?", "manual", 1)[0]["doc_id"]
        == "M-002"
    )
    assert {d["doc_type"] for d in index.search("bearing", "procedure", 5)} == {"procedure"}
    assert index.search("zzzz", None, 5) == []


def test_databricks_request_and_answer(monkeypatch):
    asked = {}

    def query_index(**kwargs):
        asked.update(kwargs)
        rows = [
            [doc_id, "t", "C", "Approved", "2 Steps", 1, "text", 0.9] for doc_id in ("OPS-MAN-050", "SOP-1")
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
    assert "section" not in index.get("SOP-1")
    assert json.loads(asked["filters_json"]) == {"approval_status": "Approved", "doc_id": "SOP-1"}
