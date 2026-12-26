"""Finds documents in a Databricks Vector Search index, or in a local file while there is no index.

Databricks now also calls this product AI Search. Set DATABRICKS_VECTOR_INDEX to use the real one.
"""

import json
import math
import os
import re
from collections import Counter
from functools import cache
from pathlib import Path
from typing import Any, Protocol

COLUMNS = ["doc_id", "title", "revision", "approval_status", "section", "page_number", "chunk_text"]
# The index has no column for the type of a document, but the ID starts with it.
ID_STARTS = {"manual": "OPS-MAN-", "procedure": "SOP-"}


def is_type(doc_id: str, doc_type: str | None) -> bool:
    """A guide is any document that is neither a manual nor a procedure."""
    if doc_type is None:
        return True
    if start := ID_STARTS.get(doc_type):
        return doc_id.startswith(start)
    return not doc_id.startswith(tuple(ID_STARTS.values()))


DOCUMENTS = Path(__file__).with_name("sample_documents.json")


class Index(Protocol):
    source: str

    def search(self, text: str, doc_type: str | None, limit: int) -> list[dict[str, Any]]: ...
    def get(self, doc_id: str) -> dict[str, Any] | None: ...


class DatabricksIndex:
    """A Delta Sync index whose embeddings Databricks computes, on a standard endpoint.

    The SDK finds its own credentials: DATABRICKS_HOST with DATABRICKS_CLIENT_ID and
    DATABRICKS_CLIENT_SECRET for a service principal, or with DATABRICKS_TOKEN.
    """

    source = "databricks"

    def __init__(self, name: str):
        from databricks.sdk import WorkspaceClient

        self._name = name
        self._indexes = WorkspaceClient().vector_search_indexes

    def search(self, text: str, doc_type: str | None, limit: int) -> list[dict[str, Any]]:
        # Ask for more than needed when some will be dropped for being another type.
        found = self._query(text, {}, min(limit * 5, 100) if doc_type else limit)
        return [document for document in found if is_type(document["doc_id"], doc_type)][:limit]

    def _query(self, text: str, filters: dict[str, str], limit: int) -> list[dict[str, Any]]:
        response = self._indexes.query_index(
            index_name=self._name,
            columns=COLUMNS,
            query_text=text,
            # Drafts must never be given out as instructions.
            filters_json=json.dumps({"approval_status": "Approved"} | filters),
            num_results=limit,
        )
        # The answer's columns are the ones asked for, followed by the score.
        names = ["content" if c.name == "chunk_text" else c.name for c in response.manifest.columns]
        return [dict(zip(names, row, strict=True)) for row in response.result.data_array or []]

    def get(self, doc_id: str) -> dict[str, Any] | None:
        found = self._query(doc_id, {"doc_id": doc_id}, 1)
        # These describe one passage, not the document.
        return {k: v for k, v in found[0].items() if k not in ("section", "page_number")} if found else None


class LocalIndex:
    """STAND-IN. Matches words in sample_documents.json. It doesn't understand meaning as embeddings do."""

    source = "local stand-in"

    def __init__(self, path: Path = DOCUMENTS):
        self._documents = json.loads(path.read_text(encoding="utf-8"))
        self._words = [
            Counter(self._split(f"{d['title']} {d['title']} {d['equipment']} {d['model']} {d['content']}"))
            for d in self._documents
        ]
        self._seen_in = Counter(word for words in self._words for word in words)

    @staticmethod
    def _split(text: str) -> list[str]:
        return [word.rstrip("s") for word in re.findall(r"[a-z0-9]+", text.lower()) if len(word) > 2]

    def search(self, text: str, doc_type: str | None, limit: int) -> list[dict[str, Any]]:
        wanted = set(self._split(text))
        results = []
        for document, words in zip(self._documents, self._words, strict=True):
            if doc_type and document["doc_type"] != doc_type:
                continue
            score = sum(
                (1 + math.log(words[word])) * math.log(1 + len(self._documents) / self._seen_in[word])
                for word in wanted
                if word in words
            )
            if score:
                results.append(document | {"score": round(score, 3)})
        return sorted(results, key=lambda result: -result["score"])[:limit]

    def get(self, doc_id: str) -> dict[str, Any] | None:
        return next((d for d in self._documents if d["doc_id"] == doc_id), None)


@cache
def index() -> Index:
    name = os.environ.get("DATABRICKS_VECTOR_INDEX")
    return DatabricksIndex(name) if name else LocalIndex()
