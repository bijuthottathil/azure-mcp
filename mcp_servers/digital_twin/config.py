import os

URI = os.environ.get("DIGITAL_TWIN_MONGODB_URI", "")
DATABASE = os.environ.get("DIGITAL_TWIN_DATABASE") or "digital_twin"
TIMEOUT_MS = 8000
