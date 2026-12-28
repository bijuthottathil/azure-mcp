"""The documents agent. Its PDFs are in Azure storage (ADLS), and it searches their text through the gateway's documents tools."""

import re
from typing import Any

from .gateway_client import Gateway
from .specialist import Specialist

HOW_TO = re.compile(
    r"\b(?:how (?:do|should|can|often|to)|procedures?|manuals?|guides?|documents?|instructions?|steps|torque|limits?|safety|lock ?out"
    r" (?:a|the)|replac\w+|what should|h2s|repair reports?|last time)\b",
    re.IGNORECASE,
)


async def scripted(gateway: Gateway, task: str, _: str) -> Any:
    arguments: dict[str, Any] = {"question": task, "limit": 3}
    if re.search(r"\bcp-|compressor", task, re.IGNORECASE):
        arguments["machine_type"] = "compressor"
    elif re.search(r"\bgt-|turbine", task, re.IGNORECASE):
        arguments["machine_type"] = "gas turbine"
    return {"passages from documents": await gateway.call("documents_search", arguments)}


agent = Specialist(
    "documents",
    "You search manuals, procedures, safety rules, guides and reports of earlier repairs: how to do a job, what to do at an "
    "alarm, what a health score means, and what was learned last time. Name the document's ID, version and page behind "
    "each fact. Keep warnings, numbers and the order of steps exactly. For how to do a job, read the whole document. "
    "A search always finds the nearest text, so check that it is about the same part and the same job. If it is about another "
    "part, such as a bearing when the question is about a gearbox, answer only that no document covers it, and don't give "
    "that document's steps. For a "
    "machine with a problem, look for reports about that machine too.",
    scripted,
    title="Documents agent",
    about="PDFs: manuals, procedures, safety rules and repair reports",
)
