"""Runs the Databricks tools on this computer, with your own Databricks sign-in, for the gateway in Docker.

    uv run --group databricks python -m mcp_servers.databricks.local

Uses the DEFAULT profile in ~/.databrickscfg unless DATABRICKS_CONFIG_PROFILE names another. Your sign-in stays
here: the gateway only sends questions, with the token DATABRICKS_MCP_TOKEN from .env.
"""

import logging
import os
import sys
from pathlib import Path

from dotenv import dotenv_values

PORT = 8210


def main() -> None:
    settings = dotenv_values(Path(__file__).parents[2] / ".env")
    token = settings.get("DATABRICKS_MCP_TOKEN") or ""
    if len(token) < 32:
        sys.exit("Set DATABRICKS_MCP_TOKEN in .env to at least 32 random characters.")
    os.environ.setdefault("DATABRICKS_CONFIG_PROFILE", "DEFAULT")
    os.environ["DATABRICKS_VECTOR_INDEX"] = (
        settings.get("DATABRICKS_VECTOR_INDEX") or "eka_dev.knowledge.doc_chunks_index"
    )
    if catalog := settings.get("DATABRICKS_CATALOG"):
        os.environ["DATABRICKS_CATALOG"] = catalog

    # These read the settings above when they are imported.
    from gateway.auth import AgentTokens

    from .server import server

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    server.auth = AgentTokens({"gateway": token})
    server.run(
        "http",
        host="127.0.0.1",
        port=PORT,
        path="/mcp",
        show_banner=False,
        stateless_http=True,
        # The gateway calls it host.docker.internal. Every request needs the token.
        host_origin_protection=False,
    )


if __name__ == "__main__":
    main()
