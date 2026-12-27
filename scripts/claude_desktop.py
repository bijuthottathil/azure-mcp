"""Connects Claude Desktop to the gateway on this computer, or in Azure. Claude Desktop starts it: see README.md.

Claude Desktop talks to local servers through a program's input and output, so this passes messages on to the
gateway. It reads the developer token from .env, so the token isn't in Claude Desktop's settings.
CLAUDE_DESKTOP_GATEWAY_URL and CLAUDE_DESKTOP_GATEWAY_TOKEN in .env choose another gateway, such as the one in Azure.
"""

import sys
from pathlib import Path

from dotenv import dotenv_values
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server import create_proxy

URL = "http://127.0.0.1:8200/mcp"


def main() -> None:
    settings = dotenv_values(Path(__file__).parents[1] / ".env")
    url, name = URL, "GATEWAY_TOKEN_DEVELOPER"
    if other := settings.get("CLAUDE_DESKTOP_GATEWAY_URL"):
        url, name = other, "CLAUDE_DESKTOP_GATEWAY_TOKEN"  # Never send one gateway's token to another.
    token = settings.get(name)
    if not token:
        sys.exit(f"{name} isn't in .env.")
    # Long enough for Databricks to start serverless compute.
    client = Client(StreamableHttpTransport(url, auth=token), timeout=120)
    create_proxy(client, name="azure-mcp-gateway").run("stdio", show_banner=False)


if __name__ == "__main__":
    main()
