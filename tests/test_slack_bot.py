from agents.plain import readable
from agents.slack_bot import FAILED, on_mention


class FakeSlack:
    def __init__(self):
        self.posted, self.updated = [], []

    async def chat_postMessage(self, **message):
        self.posted.append(message)
        return {"ts": "9.9"}

    async def chat_update(self, **message):
        self.updated.append(message)


async def mention(text, answer="It is in alarm.", **more):
    asked, slack = [], FakeSlack()

    async def ask(question):
        asked.append(question)
        if isinstance(answer, Exception):
            raise answer
        return answer

    event = {"channel": "C1", "ts": "1.1", "text": text} | more
    await on_mention(event, slack, {"C1"}, ask)
    return asked, slack


async def test_answers_in_the_thread():
    asked, slack = await mention("<@U123> How is CP-201?")
    assert asked == ["How is CP-201?"]
    assert slack.posted[0]["thread_ts"] == "1.1"
    assert slack.updated[0]["ts"] == "9.9"
    assert slack.updated[0]["blocks"][0]["text"] == "It is in alarm."
    _, slack = await mention("<@U123> And now?", thread_ts="0.5")
    assert slack.posted[0]["thread_ts"] == "0.5"


async def test_stays_quiet_elsewhere_and_with_bots():
    for more in ({"channel": "C2"}, {"bot_id": "B1"}):
        asked, slack = await mention("<@U123> How is CP-201?", **more)
        assert not asked and not slack.posted


async def test_empty_failing_and_unsafe_answers():
    asked, slack = await mention("<@U123>")
    assert not asked and "CP-201" in slack.posted[0]["text"]
    _, slack = await mention("<@U123> How is CP-201?", RuntimeError("secret detail"))
    assert slack.updated[0]["text"] == FAILED
    _, slack = await mention("<@U123> How is CP-201?", "<!channel> " + "x" * 20_000)
    text = slack.updated[0]["blocks"][0]["text"]
    assert "<!" not in text and len(text) < 12_000


def test_plain_answers():
    text = readable({"alarms": [{"event_id": f"E{n}", "value": n, "closed": None} for n in range(12)]})
    assert text.startswith("**Alarms**\n- event id: E0, value: 0\n") and text.endswith("- and 2 more")
    assert readable({"documents": []}) == "No document matches."
