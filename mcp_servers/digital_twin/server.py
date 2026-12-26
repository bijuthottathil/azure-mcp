from fastmcp import FastMCP

from mcp_servers.common import READ_ONLY

from . import tools

server = FastMCP("digital_twin", mask_error_details=True)
for function in (
    tools.search_assets,
    tools.get_asset,
    tools.get_telemetry,
    tools.get_asset_health,
):
    server.tool(function, annotations=READ_ONLY)
