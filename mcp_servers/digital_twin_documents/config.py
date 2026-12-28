"""Shared by the tools, which search, and scripts/load_documents.py, which fills the collection."""

COLLECTION = "document_chunks"
INDEX = "document_vectors"
MODEL = "text-embedding-3-small"  # After a change, load every document again.
DIMENSIONS = 1536
EVERY_MACHINE = "every machine"  # In applies_to: the document is about all of them.
