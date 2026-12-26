from fastmcp import FastMCP

from mcp_servers.common import READ_ONLY

from . import tools

server = FastMCP("postgres", mask_error_details=True)
for function in (
    tools.get_work_orders,
    tools.get_work_order_details,
    tools.search_spare_parts,
    tools.get_maintenance_costs,
):
    server.tool(function, annotations=READ_ONLY)
