from typing import Any

from .gateway_client import Gateway
from .specialist import Specialist

JOB_WORDS = ("replac", "repair", "procedure", "fix", "wash", "investigat", "should")


async def scripted(gateway: Gateway, task: str, context: str) -> Any:
    # Another agent may have found the machine that the question is about.
    question = f"{task} {context}"[:500]
    job = any(word in task.lower() for word in JOB_WORDS)
    tool = "databricks_search_procedures" if job else "databricks_search_technical_documents"
    return await gateway.call(tool, {"question": question, "limit": 2})


agent = Specialist(
    "knowledge",
    "You search equipment manuals, maintenance procedures and guides. Name the document ID behind each fact. "
    "If a result's source is 'local stand-in', the documents are sample data.",
    scripted,
)
