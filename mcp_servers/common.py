"""Shared by the MCP servers."""

from mcp_types import ToolAnnotations

# The gateway lets an agent use a tool only if it is marked read-only, or is named in its write_tools.
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
