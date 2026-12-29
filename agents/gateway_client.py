"""Turns the gateway's MCP tools into tools LangChain agents can call."""

import json
import logging
import os
from typing import Any, Self, TypedDict

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError
from langchain_core.tools import StructuredTool, ToolException

URL = os.environ.get("GATEWAY_URL", "http://127.0.0.1:8200/mcp")
# Off by default: arguments can hold private data, such as staff names.
LOG_ARGUMENTS = os.environ.get("LOG_TOOL_ARGUMENTS") == "1"
logger = logging.getLogger(__name__)
# What must reach the final answer exactly as the tool gave it, because a model once dropped it: a machine in alarm, or that
# somebody's certification has expired. The tool, and the part of its result to keep. None keeps all of it.
REPAIR_STAFF = "databricks_find_repair_staff"
KEEP = {"digital_twin_search_assets": "all_in_alarm", REPAIR_STAFF: None}
ROSTER = "databricks_get_shift_roster"
SHORT = 50  # Rows. One day at every site is about 30.


class Repair(TypedDict):
    certifications: list[str]
    site: str | None


Needs = dict[str, Repair]
"""For each machine, what its own record says a repair needs, and where the machine is."""


class Gateway:
    """One agent's connection. The gateway decides from the token which tools this agent gets."""

    def __init__(self, agent: str, needs: Needs | None = None, url: str = URL):
        token = os.environ.get(f"GATEWAY_TOKEN_{agent.upper()}")
        if not token:
            raise RuntimeError(f"Set GATEWAY_TOKEN_{agent.upper()} for the {agent} agent.")
        # Long enough for a gateway that has scaled to zero to start again.
        self._agent = agent
        self._client = Client(StreamableHttpTransport(url, auth=token), timeout=60, init_timeout=60)
        self.calls: list[str] = []
        self.kept: list[dict[str, Any]] = []
        self.needs: Needs = dict(needs or {})
        self.passages: list[str] = []
        """What was read in documents, each with its title."""

    async def __aenter__(self) -> Self:
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *error: object) -> None:
        await self._client.__aexit__(*error)

    async def call(self, name: str, arguments: dict[str, Any]) -> Any:
        """Call a tool and return its data as plain lists, dictionaries and values."""
        if name == REPAIR_STAFF:
            arguments = self._with_real_needs(arguments)
        self.calls.append(name)
        if LOG_ARGUMENTS:
            logger.info(
                "agent=%s tool=%s arguments=%s", self._agent, name, json.dumps(arguments, default=str)
            )
        result = await self._client.call_tool(name, arguments)
        content = result.structured_content
        # MCP wraps an answer that isn't an object, such as a list, in {"result": ...}.
        found = content["result"] if content and set(content) == {"result"} else content
        for one in found["assets"] if name == "digital_twin_search_assets" else [found]:
            if isinstance(one, dict) and one.get("repair_certifications"):
                self.needs[one["asset_id"]] = Repair(
                    certifications=one["repair_certifications"], site=one.get("site")
                )
        if name in ("documents_search", "documents_get"):
            for one in found if isinstance(found, list) else [found | part for part in found["passages"]]:
                self.passages.append(f"{one['title']}\n{one['text']}")
        if name in KEEP:
            part = KEEP[name]
            fact = {part: found[part]} if part else {"asked": arguments, **found}
            self._keep(fact)
        if name == ROSTER and len(found) <= SHORT:  # A model once left out the night shift.
            self._keep({"asked": arguments, "roster": found})
        return found

    def _keep(self, fact: dict[str, Any]) -> None:
        if fact not in self.kept:
            self.kept.append(fact)

    def _with_real_needs(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """A model that leaves out a certification would get people who may not do the repair."""
        machine = str(arguments.get("asset_id") or "").strip().upper()
        if machine not in self.needs:
            raise ToolError(
                "Which certifications this repair needs isn't known, so nothing was looked up. Give the machine's ID. If you did, "
                "say that the asset agent must first look up that machine, and don't say who may repair it."
            )
        site, asked = self.needs[machine]["site"], str(arguments.get("site") or "").strip()
        # A model once guessed the site, and found nobody.
        if site and asked and asked.lower() != site.lower():
            raise ToolError(
                f"{machine} is at {site}, not at {asked}, so nothing was looked up. Use {site}. If the question itself names "
                "another site, leave out the site: the answer then says where each person works."
            )
        return arguments | {"asset_id": machine, "certifications": self.needs[machine]["certifications"]}

    async def tools(self) -> list[StructuredTool]:
        return [self._convert(tool) for tool in await self._client.list_tools()]

    def _convert(self, tool: Any) -> StructuredTool:
        async def run(**arguments: Any) -> str:
            try:
                return json.dumps(await self.call(tool.name, arguments), default=str)
            except ToolError as error:
                raise ToolException(str(error)) from error

        return StructuredTool(
            name=tool.name,
            description=tool.description or "",
            args_schema=tool.input_schema,
            coroutine=run,
            handle_tool_error=True,  # The model reads the error and can try something else.
        )
