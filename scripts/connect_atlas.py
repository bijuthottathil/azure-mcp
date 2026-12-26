"""Puts your MongoDB Atlas connection into .env, after testing it.

    uv run python -m scripts.connect_atlas <cluster address> [user]

Asks for the database user, unless you name one, and for the password without showing it. If the connection fails,
.env stays as it is.
"""

import re
import sys
from urllib.parse import quote

from pymongo import MongoClient
from pymongo.errors import OperationFailure, PyMongoError

from scripts.env_file import ask_secret, save

NAME = "DIGITAL_TWIN_MONGODB_URI"


def main() -> None:
    if not 2 <= len(sys.argv) <= 3 or not re.fullmatch(r"[\w.-]+\.mongodb\.net", sys.argv[1]):
        sys.exit(__doc__)
    host = sys.argv[1]
    user = sys.argv[2] if len(sys.argv) == 3 else input("Database user, as Atlas shows it: ").strip()
    if not user:
        sys.exit("No user given. .env wasn't changed.")
    password = ask_secret(f"Password for {user}")
    print(f"Trying {user} with a password of {len(password)} characters.")
    uri = f"mongodb+srv://{quote(user, safe='')}:{quote(password, safe='')}@{host}/"
    try:
        with MongoClient(uri, serverSelectionTimeoutMS=15000) as client:
            count = client["digital_twin"].assets.count_documents({})
            status = client.admin.command("connectionStatus")
    except OperationFailure as error:
        if error.code == 13:
            sys.exit(f"The password is right, but {user} may not read digital_twin. .env wasn't changed.")
        sys.exit(f"Atlas says the user or password is wrong (code {error.code}). .env wasn't changed.")
    except (PyMongoError, ValueError) as error:
        sys.exit(f"Atlas couldn't be reached ({type(error).__name__}). .env wasn't changed.")
    save({NAME: uri})
    print(f"Connected: digital_twin has {count} assets. Saved to .env.")
    roles = {role["role"] for role in status["authInfo"]["authenticatedUserRoles"]}
    if roles - {"read", "readAnyDatabase"}:
        print(
            f"Warning: {user} can do more than read ({', '.join(sorted(roles))}). A read-only user is safer."
        )


if __name__ == "__main__":
    main()
