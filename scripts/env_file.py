"""Asks for secrets without showing them, and changes .env safely. Shared by the connect scripts."""

import os
import re
import subprocess
import sys
from getpass import getpass
from pathlib import Path

ENV = Path(__file__).parents[1] / ".env"


def ask_secret(name: str) -> str:
    secret = getpass(f"{name} (paste it, or just press Enter to use what you copied): ").strip()
    if not secret:
        secret = subprocess.run(["pbpaste"], capture_output=True, text=True, check=False).stdout.strip()
    if not secret or "\n" in secret:
        sys.exit("Nothing usable was given or copied. .env wasn't changed.")
    return secret


def save(values: dict[str, str], path: Path = ENV) -> None:
    ours = re.compile(rf"#?\s*({'|'.join(map(re.escape, values))})=")
    lines = [line for line in path.read_text().splitlines() if not ours.match(line)]
    new = path.with_name(".env.new")
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write("\n".join([*lines, *(f"{name}={value}" for name, value in values.items())]) + "\n")
    os.replace(new, path)
