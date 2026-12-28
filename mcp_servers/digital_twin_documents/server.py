from fastmcp import FastMCP

from mcp_servers.common import READ_ONLY

from . import tools

server = FastMCP("documents", mask_error_details=True)
server.tool(tools.search, annotations=READ_ONLY)
server.tool(tools.get, annotations=READ_ONLY)
server.tool(tools.list_all, name="list", annotations=READ_ONLY)
