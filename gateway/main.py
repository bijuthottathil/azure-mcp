"""The one address that agents talk to: http://<host>:<port>/mcp"""

import logging
import os
import sys

from fastmcp import FastMCP
from fastmcp.server.auth import AuthProvider
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from .auth import ConfigError, create_verifier, load_policies
from .registry import connect
from .routing import AccessControl


def build_gateway(auth: AuthProvider | None = None) -> FastMCP:
    policies = load_policies()
    gateway = FastMCP(
        "mcp-gateway",
        instructions="A digital twin of gas turbines and compressors: assets, telemetry and health, "
        "and staff, leave, shifts, certifications and work orders, and "
        "manuals, procedures and repair reports. All tools only read.",
        auth=auth or create_verifier(policies),
        middleware=[AccessControl(policies)],
        mask_error_details=True,
    )
    connect(gateway)

    @gateway.custom_route("/healthz", methods=["GET"])
    async def healthz(_: Request) -> PlainTextResponse:
        return PlainTextResponse("ok")

    return gateway


def main() -> None:
    logging.basicConfig(
        stream=sys.stdout, level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s"
    )
    try:
        gateway = build_gateway()
    except ConfigError as error:
        sys.exit(f"The gateway can't start. {error}")
    gateway.run(
        "http",
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8200")),
        path="/mcp",
        show_banner=False,
        stateless_http=True,  # Any copy can answer any request, so Azure can add and remove copies.
        # Every request needs a bearer token, which a web page doing DNS rebinding doesn't have.
        host_origin_protection=False,
    )


if __name__ == "__main__":
    main()
