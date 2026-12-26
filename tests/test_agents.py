"""The workflow with a scripted model in place of a real one, and with the gateway replaced."""

from datetime import date

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool

from agents import asset_mongodb_agent, hr_databricks_agent, specialist, supervisor
from agents.plain import readable
from agents.supervisor import Plan, Task, build_graph, scripted_plan


def agents(question, findings=()):
    return [task.agent for task in scripted_plan(question, list(findings))]


def test_scripted_routing():
    assert agents("Show maintenance cost by site") == []  # Nothing here has costs or stock.
    assert agents("Which spare parts are low on stock?") == []
    assert agents("Which compressor is in trouble, and why?") == ["asset"]
    assert agents("How do I replace a dry gas seal?") == ["knowledge"]
    assert agents("What should I do about CP-201?") == ["asset"]
    assert agents("Who is on shift at Station Alpha tonight?") == ["hr"]
    assert agents("Which certifications expire soon?") == ["hr"]
    for question in (
        "How many employees do we have?", "Which department does S. Patel work in?", "Show departments",
        "How many people are on leave this month?", "Which technicians are at Station Charlie?",
        "List electricians", "How many contractors are there?", "Show HR data", "please latest leave requests",
    ):  # fmt: skip
        assert agents(question) == ["hr"], question
    assert agents("What is wrong with CP-201, and who is on call?") == ["asset", "hr"]
    found = [{"agent": "asset", "task": "", "tools": [], "found": {}}]
    assert agents("What should I do about CP-201?", found) == ["knowledge"]


async def test_workflow_with_a_model(monkeypatch):
    called = []

    @tool
    def digital_twin_get_asset(asset_id: str) -> str:
        """Get an asset."""
        called.append(asset_id)
        return "CP-201 is in alarm"

    class FakeGateway:
        def __init__(self, agent):
            self.calls = ["digital_twin_get_asset"]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_): ...

        async def tools(self):
            return [digital_twin_get_asset]

    plans = iter([Plan(tasks=[Task(agent="asset", task="Look up CP-201")]), Plan(tasks=[])])
    call = {"name": "digital_twin_get_asset", "args": {"asset_id": "CP-201"}, "id": "1"}

    class FakeModel(GenericFakeChatModel):
        def bind_tools(self, tools, **_):
            return self

        def with_structured_output(self, *_, **__):
            return RunnableLambda(lambda _: next(plans))

    model = FakeModel(
        messages=iter(
            [AIMessage("", tool_calls=[call]), AIMessage("CP-201 is in alarm."), AIMessage("It is in alarm.")]
        )
    )
    monkeypatch.setattr(specialist, "Gateway", FakeGateway)
    state = await build_graph(model).ainvoke({"question": "How is CP-201?"})
    assert called == ["CP-201"]
    assert state["answer"] == "It is in alarm."
    assert state["findings"][0]["found"] == "CP-201 is in alarm."


async def test_an_agent_without_tools_does_not_ask_the_model(monkeypatch):
    class FakeGateway:
        def __init__(self, agent):
            self.calls = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_): ...

        async def tools(self):
            return []

    monkeypatch.setattr(specialist, "Gateway", FakeGateway)
    model = GenericFakeChatModel(messages=iter([AIMessage("Technician 402 is on call.")]))
    found, tools = await hr_databricks_agent.agent.work("Who is on call?", "", model)
    assert "unavailable" in found and tools == []


STAFF = [
    {"name": name, "job_title": title, "department": department, "site": site, "manager": manager,
     "employment_type": kind}
    for name, title, department, site, manager, kind in (
        ("Marcus Reid", "Maintenance Manager", "Maintenance", "Station Alpha", "", "EMPLOYEE"),
        ("S. Patel", "Mechanical Technician", "Maintenance", "Station Charlie", "Marcus Reid", "EMPLOYEE"),
        ("Viktor Ilic", "Field Operator", "Operations", "Station Charlie", "Helen Brandt", "CONTRACTOR"),
    )
]  # fmt: skip


async def hr(question):
    """What the scripted HR agent answers, and its last tool call."""
    calls = []

    class FakeGateway:
        async def call(self, name, arguments):
            calls.append((name.removeprefix("databricks_"), arguments))
            return STAFF if name == "databricks_search_staff" else []

    return await hr_databricks_agent.scripted(FakeGateway(), question, ""), calls[-1] if calls else None


async def test_scripted_hr_agent_picks_the_tool():
    async def asked(question):
        return (await hr(question))[1]

    assert await asked("Which certifications expire soon at station bravo?") == (
        "get_expiring_certifications",
        {"site": "Station Bravo"},
    )
    name, arguments = await asked("Who is certified for lockout tagout?")
    assert name == "find_certified_staff" and arguments["certification"] == "lockout"
    assert (await asked("Who has high voltage safety?"))[1]["certification"] == "high voltage"
    assert (await asked("When does S. Patel's certification expire?"))[1]["name"] == "S. Patel"
    name, arguments = await asked("Who is on call this week?")
    assert name == "get_shift_roster" and arguments["on_call"] and arguments["days"] == 7
    assert (await asked("Who is on the night shift on 2026-12-28?"))[1] == {
        "shift_type": "NIGHT", "start": "2026-12-28", "days": 1,
    }  # fmt: skip
    assert await asked("please latest leave requests") == ("get_leave_requests", {})
    assert await asked("pending leave requests for Patel") == (
        "get_leave_requests",
        {"name": "S. Patel", "status": "PENDING"},
    )
    assert (await asked("Who is on leave?"))[1]["start"] == date.today().isoformat()


async def test_scripted_hr_agent_reads_the_directory():
    async def names(question):
        found = (await hr(question))[0]
        return [one["name"] for one in next(v for v in found.values() if isinstance(v, list))]

    assert (await hr("How many employees do we have?"))[0]["number of people"] == 3
    assert await names("Who is the maintenance manager?") == ["Marcus Reid"]
    assert await names("Which technicians are at Station Charlie?") == ["S. Patel"]
    assert await names("Who reports to Marcus Reid?") == ["S. Patel"]
    assert await names("How many contractors are there?") == ["Viktor Ilic"]


async def test_scripted_hr_agent_says_when_it_cannot_answer():
    assert (await hr("Who is on sick leave?")) == (hr_databricks_agent.CANT, None)
    assert (await hr("Show HR data"))[0] == hr_databricks_agent.HELP
    assert (await hr("Who can work on CP-201?"))[0] == hr_databricks_agent.HELP


def test_dates_in_hr_questions():
    today = date(2026, 12, 26)  # A Saturday
    assert hr_databricks_agent.when("on 28 december", today) == (date(2026, 12, 28), 1)
    assert hr_databricks_agent.when("on january 3rd", today) == (date(2027, 1, 3), 1)
    assert hr_databricks_agent.when("on monday", today) == (date(2026, 12, 28), 1)
    assert hr_databricks_agent.when("next week", today) == (date(2026, 12, 28), 7)
    assert hr_databricks_agent.when("this month", today) == (date(2026, 12, 1), 31)


async def test_one_failure_keeps_the_rest(monkeypatch):
    async def work(self, *_):
        if self.name == "asset":
            raise RuntimeError("secret detail")
        return {"ok": 1}, ["t"]

    monkeypatch.setattr(specialist.Specialist, "work", work)
    state = await supervisor.build_graph(None).ainvoke(
        {"question": "What is wrong with CP-201, and who is on call?"}
    )
    assert "The asset agent failed" in state["answer"] and "secret" not in state["answer"]
    assert "ok: 1" in state["answer"]


async def test_scripted_asset_agent_answer_is_readable():
    class FakeGateway:
        async def call(self, name, _):
            if name == "digital_twin_get_asset":
                return {"asset_id": "CP-201", "name": "South Station compressor", "status": "alarm"}
            over = {"sensor": "vibration", "value": 7.5, "unit": "mm/s", "alarm": 7, "trip": 11}
            return {"prediction": {"health_score": 38, "remaining_life_days": 12}, "over_limit": [over]}

    answer = readable(await asset_mongodb_agent.scripted(FakeGateway(), "What should I do about CP-201?", ""))
    assert "**CP-201**" in answer and "vibration is 7.5 mm/s" in answer and "12 days" in answer
