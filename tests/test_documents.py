"""The documents, without Azure, OpenAI or MongoDB."""

import json

import pytest
from fastmcp.exceptions import ToolError

from mcp_servers.digital_twin_documents import tools
from scripts.load_documents import LONGEST, passages


def test_passages_keep_their_section_and_page():
    pages = [
        "SOP-1 v2 | page 1 | Invented\nA title\nSection 1: Purpose\nWhy.\nSection 2: Steps\nStep 1. Lock out.",
        "SOP-1 v2 | page 2 | Invented\n" + "\n".join(f"Step {n}. {'x' * 300}." for n in range(2, 8)),
    ]
    made = passages(pages)
    assert [one["page"] for one in made][:3] == [1, 1, 2] and made[-1]["page"] == 2
    assert made[0]["text"] == "Section 1: Purpose\nWhy."
    assert made[-1]["text"].startswith("Section 2: Steps (continued)\nStep")
    assert all(len(one["text"]) < LONGEST + 400 for one in made)
    assert "Invented" not in json.dumps(made)


class Found:
    def __init__(self, rows):
        self.rows = rows

    async def to_list(self):
        return self.rows


@pytest.fixture
def chunks(monkeypatch):
    class Collection:
        rows, asked, empty = [], None, False

        async def aggregate(self, pipeline):
            self.asked = pipeline
            return Found(self.rows)

        async def find_one(self, *_):
            return None if self.empty else {"_id": 1}

    fake = Collection()

    async def vector(_):
        return [0.0]

    monkeypatch.setattr(tools, "database", lambda: {"document_chunks": fake})
    monkeypatch.setattr(tools, "_vector", vector)
    return fake


async def test_search_leaves_out_what_does_not_fit(chunks):
    chunks.rows = [{"document_id": "SOP-1", "score": 0.8}, {"document_id": "SOP-2", "score": 0.5}]
    assert [one["document_id"] for one in await tools.search("How?", machine_type="compressor")] == ["SOP-1"]
    assert chunks.asked[0]["$vectorSearch"]["filter"] == {
        "applies_to": {"$in": ["compressor", "every machine"]}
    }


async def test_nothing_loaded_is_not_an_empty_answer(chunks):
    chunks.empty = True
    with pytest.raises(ToolError, match="No documents have been loaded"):
        await tools.search("How do I replace a bearing?")
