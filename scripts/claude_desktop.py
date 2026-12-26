"""Connects Claude Desktop to the gateway on this computer. Claude Desktop starts it: see README.md.

Claude Desktop talks to local servers through a program's input and output, so this passes messages on to the
gateway. It reads the developer token from .env, so the token isn't in Claude Desktop's settings.
"""

import sys
from pathlib import Path

from dotenv import dotenv_values
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server import create_proxy

URL = "http://127.0.0.1:8200/mcp"


def main() -> None:
    token = dotenv_values(Path(__file__).parents[1] / ".env").get("GATEWAY_TOKEN_DEVELOPER")
    if not token:
        sys.exit("GATEWAY_TOKEN_DEVELOPER isn't in .env.")
    # Long enough for Databricks to start serverless compute.
    client = Client(StreamableHttpTransport(URL, auth=token), timeout=120)
    create_proxy(client, name="azure-mcp-gateway").run("stdio", show_banner=False)


if __name__ == "__main__":
    main()
