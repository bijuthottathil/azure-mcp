"""Shows each agent only its own tools, checks every call, and writes the audit log."""

import logging
import time
from collections.abc import Mapping, Sequence

from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools.base import Tool, ToolResult
from mcp_types import CallToolRequestParams

from .auth import Policy

audit_log = logging.getLogger("gateway.audit")


class AccessControl(Middleware):
    def __init__(self, policies: Mapping[str, Policy]):
        self._policies = policies

    def _caller(self) -> tuple[str, Policy]:
        token = get_access_token()
        agent = token.claims.get("agent", "unknown") if token else "unknown"
        return agent, self._policies.get(agent, Policy(()))

    async def on_list_tools(self, context: MiddlewareContext, call_next: CallNext) -> Sequence[Tool]:
        _, policy = self._caller()
        return [tool for tool in await call_next(context) if policy.allows(tool)]

    async def on_call_tool(
        self,
        context: MiddlewareContext[CallToolRequestParams],
        call_next: CallNext[CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        agent, policy = self._caller()
        name = context.message.name
        started = time.perf_counter()
        outcome = "refused"
        try:
            tool = await context.fastmcp_context.fastmcp.get_tool(name)
            if tool is None or not policy.allows(tool):
                # The same answer either way, so an agent can't find out what else exists.
                raise ToolError(f"The {agent} agent has no tool called {name}.")
            outcome = "error"
            result = await call_next(context)
            outcome = "error" if result.is_error else "ok"
            return result
        finally:
            # Arguments can hold private data, so they aren't logged.
            ms = (time.perf_counter() - started) * 1000
            audit_log.info("agent=%s tool=%r outcome=%s ms=%.0f", agent, name, outcome, ms)
