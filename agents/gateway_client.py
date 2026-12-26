"""Turns the gateway's MCP tools into tools LangChain agents can call."""

import json
import logging
import os
from typing import Any, Self

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError
from langchain_core.tools import StructuredTool, ToolException

URL = os.environ.get("GATEWAY_URL", "http://127.0.0.1:8200/mcp")
# Off by default: arguments can hold private data, such as staff names.
LOG_ARGUMENTS = os.environ.get("LOG_TOOL_ARGUMENTS") == "1"
logger = logging.getLogger(__name__)


class Gateway:
    """One agent's connection. The gateway decides from the token which tools this agent gets."""

    def __init__(self, agent: str, url: str = URL):
        token = os.environ.get(f"GATEWAY_TOKEN_{agent.upper()}")
        if not token:
            raise RuntimeError(f"Set GATEWAY_TOKEN_{agent.upper()} for the {agent} agent.")
        # Long enough for a gateway that has scaled to zero to start again.
        self._agent = agent
        self._client = Client(StreamableHttpTransport(url, auth=token), timeout=60, init_timeout=60)
        self.calls: list[str] = []

    async def __aenter__(self) -> Self:
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *error: object) -> None:
        await self._client.__aexit__(*error)

    async def call(self, name: str, arguments: dict[str, Any]) -> Any:
        """Call a tool and return its data as plain lists, dictionaries and values."""
        self.calls.append(name)
        if LOG_ARGUMENTS:
            logger.info(
                "agent=%s tool=%s arguments=%s", self._agent, name, json.dumps(arguments, default=str)
            )
        result = await self._client.call_tool(name, arguments)
        content = result.structured_content
        # MCP wraps an answer that isn't an object, such as a list, in {"result": ...}.
        return content["result"] if content and set(content) == {"result"} else content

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
