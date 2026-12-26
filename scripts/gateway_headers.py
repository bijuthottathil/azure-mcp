"""Prints the gateway's sign-in header for Claude Code, from .env. Used by .mcp.json."""

import json
from pathlib import Path

for line in (Path(__file__).parent.parent / ".env").read_text().splitlines():
    if line.startswith("GATEWAY_TOKEN_DEVELOPER="):
        print(json.dumps({"Authorization": "Bearer " + line.split("=", 1)[1].strip()}))
