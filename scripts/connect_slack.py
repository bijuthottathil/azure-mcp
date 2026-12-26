"""Puts your Slack app's two tokens into .env, after testing them.

    uv run python -m scripts.connect_slack <channel ID> [another channel ID ...]

The bot answers only in the channels you name. If a token doesn't work, .env stays as it is.
"""

import re
import sys

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from scripts.env_file import ask_secret, save


def token(name: str, start: str) -> str:
    value = ask_secret(name)
    if not value.startswith(start):
        sys.exit(f"That isn't it: this token starts with {start}. .env wasn't changed.")
    return value


def main() -> None:
    channels = sys.argv[1:]
    if not channels or not all(re.fullmatch(r"[CG][A-Z0-9]{8,}", channel) for channel in channels):
        sys.exit(__doc__)
    try:
        bot = token("Bot User OAuth Token", "xoxb-")
        who = WebClient(token=bot).auth_test()
        print(f"Works: bot {who['user']} in the workspace {who['team']}.")
        app = token("App-Level Token", "xapp-")
        WebClient().apps_connections_open(app_token=app)
        print("Works: Socket Mode is on.")
    except SlackApiError as error:
        sys.exit(f"Slack refused that token ({error.response['error']}). .env wasn't changed.")
    save({"SLACK_BOT_TOKEN": bot, "SLACK_APP_TOKEN": app, "SLACK_CHANNELS": ",".join(channels)})
    print(f"Saved to .env. Now invite the bot in the channel: /invite @{who['user']}")


if __name__ == "__main__":
    main()
