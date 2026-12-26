"""Creates .env with random passwords and tokens for local use. Never replaces an existing .env."""

import os
import secrets
import sys
from pathlib import Path

ENV = Path(__file__).parent.parent / ".env"
TEMPLATE = ENV.with_name(".env.example")

if ENV.exists():
    sys.exit(".env already exists, so it was left as it is.")
lines = [
    line + secrets.token_hex(24) if line.endswith("=") and not line.startswith("#") else line
    for line in TEMPLATE.read_text().splitlines()
]
with open(os.open(ENV, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
    file.write("\n".join(lines) + "\n")
print("Created .env. It holds secrets, so don't share it or commit it.")
