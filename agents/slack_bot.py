"""Answers questions in Slack: mention the bot in an allowed channel, and it replies in the thread.

It connects out to Slack (Socket Mode), so it needs no public address. It has no database credentials: it asks the
agents, as anyone with the API key can.
"""

import asyncio
import logging
import os
import re
import sys
from typing import Any

import httpx
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from slack_bolt.async_app import AsyncApp

logger = logging.getLogger(__name__)
MENTION = re.compile(r"<@[A-Z0-9]+>")
MOST = 11_000  # Slack takes 12,000 characters in a markdown block.
HELP = "Ask me about a machine, for example: *What should I do about CP-201?*"
FAILED = (
    "Sorry, I couldn't get an answer. Please try again, or check the logs of the slack and agents containers."
)


def blocks(text: str) -> dict[str, Any]:
    # Data must not be able to notify people, such as with <!channel>.
    text = re.sub(r"<(?=[!@#])", "‹", text)
    if len(text) > MOST:
        text = text[:MOST].rstrip() + "\n\n…and more. Ask about something narrower to see the rest."
    return {"text": text[:300], "blocks": [{"type": "markdown", "text": text}]}


async def ask_agents(question: str) -> str:
    url = os.environ.get("AGENTS_URL", "http://127.0.0.1:8300/ask")
    async with httpx.AsyncClient(timeout=180) as client:
        reply = await client.post(
            url, json={"question": question}, headers={"X-API-Key": os.environ["AGENTS_API_KEY"]}
        )
        reply.raise_for_status()
        return reply.json()["answer"]


async def on_mention(event: dict[str, Any], client: Any, channels: set[str], ask=ask_agents) -> None:
    channel = event["channel"]
    if channel not in channels:
        logger.warning("Ignored a question in channel %s, which isn't in SLACK_CHANNELS.", channel)
        return
    if event.get("bot_id"):
        return  # Two bots must not talk to each other for ever.
    thread = event.get("thread_ts") or event["ts"]
    question = MENTION.sub("", event.get("text", "")).strip()[:2000]
    if len(question) < 3:
        await client.chat_postMessage(channel=channel, thread_ts=thread, **blocks(HELP))
        return
    waiting = await client.chat_postMessage(channel=channel, thread_ts=thread, text="Looking that up…")
    try:
        answer = await ask(question)
    except Exception:
        logger.exception("The agents didn't answer")
        answer = FAILED
    await client.chat_update(channel=channel, ts=waiting["ts"], **blocks(answer))


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    channels = set(re.split(r"[,\s]+", os.environ.get("SLACK_CHANNELS", ""))) - {""}
    missing = [n for n in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "AGENTS_API_KEY") if not os.environ.get(n)]
    if missing or not channels:
        sys.exit(f"The Slack bot can't start. Set {', '.join(missing) or 'SLACK_CHANNELS'}. See README.md.")
    app = AsyncApp(token=os.environ["SLACK_BOT_TOKEN"])

    @app.event("app_mention")
    async def mentioned(event: dict[str, Any], client: Any) -> None:
        await on_mention(event, client, channels)

    await AsyncSocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start_async()


if __name__ == "__main__":
    asyncio.run(main())
