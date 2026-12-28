from fastmcp import FastMCP

from mcp_servers.common import READ_ONLY

from . import tools

server = FastMCP("databricks", mask_error_details=True)
for function in (
    tools.search_staff,
    tools.get_leave_requests,
    tools.get_shift_roster,
    tools.find_certified_staff,
    tools.get_expiring_certifications,
    tools.find_repair_staff,
    tools.get_work_orders,
):
    server.tool(function, annotations=READ_ONLY)
