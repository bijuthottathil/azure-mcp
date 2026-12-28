"""Puts the secrets the Azure apps need into Key Vault. Run it after the first `terraform apply`:

    python3 scripts/azure_secrets.py <key vault name> [optional secret ...]

Makes new random tokens, and asks you for the MongoDB address without showing what you type.
Secrets that are already in the vault are left as they are.
"""

import argparse
import getpass
import os
import secrets
import subprocess
import sys
import tempfile

RANDOM = ["gateway-token-asset", "gateway-token-hr", "gateway-token-documents", "gateway-token-developer", "agents-api-key"]  # fmt: skip
ASKED = ["digital-twin-mongodb-uri"]
OPTIONAL = ["databricks-client-secret", "anthropic-api-key", "openai-api-key", "slack-bot-token", "slack-app-token"]  # fmt: skip


def az(*arguments: str) -> str:
    return subprocess.run(["az", *arguments], check=True, capture_output=True, text=True).stdout


def save(vault: list[str], name: str, value: str) -> None:
    # Through a private file, because other programs can see a command's arguments.
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "value")
        with open(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600), "w") as file:
            file.write(value)
        az("keyvault", "secret", "set", *vault, "--name", name, "--file", path, "-o", "none")
    print(f"{name}: saved")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("vault")
    parser.add_argument("optional", nargs="*", help=", ".join(OPTIONAL))
    given = parser.parse_args()
    if unknown := set(given.optional) - set(OPTIONAL):
        parser.error(f"unknown optional secret: {', '.join(sorted(unknown))}")

    vault = ["--vault-name", given.vault]
    existing = set(az("keyvault", "secret", "list", *vault, "--query", "[].name", "-o", "tsv").split())
    for name in dict.fromkeys([*RANDOM, *ASKED, *given.optional]):
        if name in existing:
            print(f"{name}: already there")
            continue
        value = secrets.token_hex(24) if name in RANDOM else getpass.getpass(f"{name}: ").strip()
        if not value:
            sys.exit(f"{name} can't be empty.")
        save(vault, name, value)


if __name__ == "__main__":
    main()
