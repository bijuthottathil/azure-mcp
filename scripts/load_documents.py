"""Puts the PDFs in Azure storage, and their text in MongoDB, where the documents agent searches it.

    uv run --group documents python -m scripts.load_documents upload    copy documents/ to Azure
    uv run --group documents python -m scripts.load_documents index     read them from Azure and fill MongoDB

upload needs `az login` and DOCUMENTS_URL in .env. index also needs OPENAI_API_KEY, and asks for a MongoDB user who may
write. index reads only what changed, and removes what is gone or no longer approved.

What a PDF is about is in its metadata in Azure: document_id, title, type, version, status, applies_to (separated by
commas) and, for a repair report, asset_id. upload takes them from documents/manifest.json. A PDF without them is skipped.
"""

import argparse
import io
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from pymongo.operations import SearchIndexModel

from mcp_servers.digital_twin_documents import config
from scripts.seed_data import explain, writer_uri

ROOT = Path(__file__).parents[1]
FOLDER = ROOT / "documents"
NEEDED = ("document_id", "title", "type", "version", "status", "applies_to")
LONGEST = 1200  # Characters in one passage.
SECTION = re.compile(r"^Section \d+: .+")
STEP = re.compile(r"^(?:Step \d+\.|Warning:)")
MACHINES = {"compressor", "gas turbine"}


def passages(pages: list[str]) -> list[dict[str, Any]]:
    """One passage for each section, or more for a long one. Each starts with its section's heading."""
    made: list[dict[str, Any]] = []
    heading = ""
    for number, text in enumerate(pages, 1):
        for line in (one.strip() for one in text.splitlines()):
            if not line or re.search(r"\| page \d+ \|", line):  # The footer.
                continue
            if SECTION.match(line):
                heading = line
                made.append({"page": number, "text": line})
            elif not made:
                made.append({"page": number, "text": line})
            elif len(made[-1]["text"]) + len(line) > LONGEST and (
                STEP.match(line) or made[-1]["text"].endswith(".")
            ):
                made.append({"page": number, "text": f"{heading} (continued)\n{line}" if heading else line})
            else:
                made[-1]["text"] += f"\n{line}"
    # What is before the first section is only the title and its table, which are kept apart.
    return made[1:] if len(made) > 1 and not SECTION.match(made[0]["text"]) and heading else made


def container():
    from azure.identity import AzureCliCredential
    from azure.storage.blob import ContainerClient

    url = dotenv_values(ROOT / ".env").get("DOCUMENTS_URL") or sys.exit("Set DOCUMENTS_URL in .env.")
    return ContainerClient.from_container_url(url, credential=AzureCliCredential())


def upload() -> None:
    from azure.core.exceptions import AzureError
    from azure.storage.blob import ContentSettings

    manifest = json.loads((FOLDER / "manifest.json").read_text())
    try:
        with container() as azure:
            for name, about in manifest.items():
                details = {key: ",".join(v) if isinstance(v, list) else v for key, v in about.items() if v}
                kind = ContentSettings(content_type="application/pdf")
                azure.upload_blob(name, (FOLDER / name).read_bytes(), overwrite=True, metadata=details, content_settings=kind)  # fmt: skip
                print(f"  {name}")
    except AzureError as error:
        sys.exit(
            f"Azure refused ({type(error).__name__}). Run az login, and check that you may write to the storage."
        )
    print(f"Uploaded {len(manifest)} files.")


def read_azure() -> dict[str, dict[str, Any]]:
    """The approved documents, by file name."""
    from azure.core.exceptions import AzureError

    found: dict[str, dict[str, Any]] = {}
    try:
        with container() as azure:
            for blob in azure.list_blobs(include=["metadata"]):
                about = blob.metadata or {}
                if not blob.name.lower().endswith(".pdf"):
                    continue
                if missing := [key for key in NEEDED if not about.get(key)]:
                    print(f"  skipped {blob.name}: its metadata lacks {', '.join(missing)}")
                elif about["status"] != "approved":
                    print(f"  skipped {blob.name}: {about['status']}")
                else:
                    machines = {one.strip() for one in about["applies_to"].split(",")}
                    applies_to = [config.EVERY_MACHINE] if machines >= MACHINES else sorted(machines)
                    details = {key: about[key] for key in NEEDED} | {
                        "applies_to": applies_to,
                        "file": blob.name,
                    }
                    if about.get("asset_id"):
                        details["asset_id"] = about["asset_id"]
                    found[blob.name] = {
                        "about": details,
                        "etag": f"{blob.etag} {config.MODEL}",
                        "blob": blob.name,
                    }
    except AzureError as error:
        sys.exit(f"Azure refused ({type(error).__name__}). Run az login, and check DOCUMENTS_URL.")
    ids = [one["about"]["document_id"] for one in found.values()]
    if twice := sorted({one for one in ids if ids.count(one) > 1}):
        sys.exit(
            f"Two approved files have the same document_id: {', '.join(twice)}. Mark the old one superseded."
        )
    return found


def make_chunks(names: list[str], found: dict[str, dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    from openai import OpenAI, OpenAIError
    from pypdf import PdfReader

    key = dotenv_values(ROOT / ".env").get("OPENAI_API_KEY") or sys.exit("Set OPENAI_API_KEY in .env.")
    made = {}
    with container() as azure:
        for name in names:
            pdf = PdfReader(io.BytesIO(azure.download_blob(name).readall()))
            parts = passages([page.extract_text() for page in pdf.pages])
            if sum(len(part["text"]) for part in parts) < 100:
                print(f"  skipped {name}: it has no text, so it may be a scan")
                continue
            about = found[name]["about"]
            # The title tells the model what a passage such as "Step 3. ..." belongs to.
            texts = [f"{about['title']}\n{part['text']}" for part in parts]
            try:
                answer = OpenAI(api_key=key).embeddings.create(
                    model=config.MODEL, input=texts, dimensions=config.DIMENSIONS
                )
            except OpenAIError as error:
                sys.exit(f"OpenAI refused ({type(error).__name__}). Nothing was changed.")
            made[name] = [
                about | part | {"number": n, "etag": found[name]["etag"], "embedding": one.embedding}
                for n, (part, one) in enumerate(zip(parts, answer.data, strict=True))
            ]
    return made


def make_index(chunks: Any) -> None:
    if not any(one["name"] == config.INDEX for one in chunks.list_search_indexes()):
        fields = [{"type": "vector", "path": "embedding", "numDimensions": config.DIMENSIONS, "similarity": "cosine"},
                  {"type": "filter", "path": "applies_to"}]  # fmt: skip
        chunks.create_search_index(
            SearchIndexModel({"fields": fields}, name=config.INDEX, type="vectorSearch")
        )
        print("Building the vector index. This takes about a minute...")
    for _ in range(60):
        if any(one["name"] == config.INDEX and one.get("queryable") for one in chunks.list_search_indexes()):
            print("The vector index is ready.")
            return
        time.sleep(3)
    print("The vector index is still being built. Atlas shows it under Search & Vector Search.")


def index() -> None:
    uri = writer_uri()
    try:
        with MongoClient(uri, serverSelectionTimeoutMS=20000) as client:
            chunks = client["digital_twin"][config.COLLECTION]
            there = {
                one["_id"]: one["etag"]
                for one in chunks.aggregate([{"$group": {"_id": "$file", "etag": {"$first": "$etag"}}}])
            }
            found = read_azure()
            changed = [name for name, one in found.items() if there.get(name) != one["etag"]]
            made = make_chunks(changed, found)
            for name in [*(set(there) - set(found)), *made]:
                chunks.delete_many({"file": name})
            for name, parts in made.items():
                chunks.insert_many(parts)
                print(f"  {name}: {len(parts)} passages")
            chunks.create_index([("document_id", 1), ("number", 1)])
            print(
                f"{len(made)} documents added or changed, {len(set(there) - set(found))} removed, {len(found) - len(changed)} as before."
            )
            make_index(chunks)
    except (PyMongoError, ValueError) as error:
        sys.exit(explain(error))


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("what", choices=["upload", "index"])
    {"upload": upload, "index": index}[parser.parse_args().what]()


if __name__ == "__main__":
    main()
