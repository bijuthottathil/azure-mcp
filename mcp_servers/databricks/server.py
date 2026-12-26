from fastmcp import FastMCP

from mcp_servers.common import READ_ONLY

from . import tools

server = FastMCP("databricks", mask_error_details=True)
for function in (
    tools.search_technical_documents,
    tools.search_manuals,
    tools.search_procedures,
    tools.get_document_metadata,
    tools.search_equipment,
    tools.get_alarm_events,
    tools.get_equipment_work_orders,
):
    server.tool(function, annotations=READ_ONLY)
