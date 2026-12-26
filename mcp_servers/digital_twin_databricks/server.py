from fastmcp import FastMCP

from mcp_servers.common import READ_ONLY

from . import tools

server = FastMCP("databricks", mask_error_details=True)
for function in (
    tools.search_technical_documents,
    tools.search_manuals,
    tools.search_procedures,
    tools.search_guides,
    tools.get_document_metadata,
    tools.search_staff,
    tools.get_leave_requests,
    tools.get_shift_roster,
    tools.find_certified_staff,
    tools.get_expiring_certifications,
):
    server.tool(function, annotations=READ_ONLY)
