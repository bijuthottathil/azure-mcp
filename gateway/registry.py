"""The MCP servers behind the gateway. To add one, add a line here and its tools to policy.toml."""

import os

from fastmcp import Client, FastMCP
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server import create_proxy

from mcp_servers.databricks.server import server as databricks
from mcp_servers.digital_twin.server import server as digital_twin
from mcp_servers.postgres.server import server as postgres

SERVERS: dict[str, FastMCP] = {
    "digital_twin": digital_twin,
    "databricks": databricks,
    "postgres": postgres,
}


def remote(name: str) -> FastMCP | None:
    url, token = os.environ.get(f"{name.upper()}_MCP_URL"), os.environ.get(f"{name.upper()}_MCP_TOKEN")
    if not url:
        return None
    # Long enough for Databricks to start serverless compute.
    return create_proxy(Client(StreamableHttpTransport(url, auth=token or None), timeout=120))


def connect(gateway: FastMCP) -> None:
    """Give the gateway each server's tools, with the server's name in front: digital_twin_get_asset.

    The servers run inside the gateway to save money. To run one somewhere else, set for example
    DATABRICKS_MCP_URL and DATABRICKS_MCP_TOKEN, and the gateway calls it there instead.
    """
    for name, server in SERVERS.items():
        gateway.mount(remote(name) or server, namespace=name)
