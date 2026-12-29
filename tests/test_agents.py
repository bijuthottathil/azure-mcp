"""The workflow with a scripted model in place of a real one, and with the gateway replaced."""

from datetime import date
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from fastmcp.exceptions import ToolError
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool

from agents import asset_mongodb_agent, documents_adls_agent, hr_databricks_agent, specialist, supervisor
from agents.documents_adls_agent import Coverage
from agents.gateway_client import Gateway
from agents.main import create_app
from agents.plain import readable
from agents.supervisor import Plan, Task, build_graph, scripted_plan


def agents(question, findings=()):
    return [task.agent for task in scripted_plan(question, list(findings))]


def test_scripted_routing():
    assert agents("Show maintenance cost by site") == []  # Nothing here has costs or stock.
    assert agents("Which spare parts are low on stock?") == []
    assert agents("Which compressor is in trouble, and why?") == ["asset"]
    assert agents("How do I replace a dry gas seal?") == ["documents"]
    assert agents("What should I do about CP-201?") == ["asset", "documents"]
    assert agents("Who is on shift at North Station tonight?") == ["hr"]
    assert agents("Which certifications expire soon?") == ["hr"]
    assert agents("Show open work orders") == ["hr"]
    for question in (
        "How many employees do we have?", "Which department does S. Patel work in?", "Show departments",
        "How many people are on leave this month?", "Which technicians are at East Station?",
        "List electricians", "How many contractors are there?", "Show HR data", "please latest leave requests",
    ):  # fmt: skip
        assert agents(question) == ["hr"], question
    assert agents("What is wrong with CP-201, and who is on call?") == ["asset", "hr"]
    found = [{"agent": "asset", "task": "", "tools": [], "found": {}}]
    assert agents("What should I do about CP-201?", found) == []


async def test_workflow_with_a_model(monkeypatch):
    called = []

    @tool
    def digital_twin_get_asset(asset_id: str) -> str:
        """Get an asset."""
        called.append(asset_id)
        return "CP-201 is in alarm"

    class FakeGateway:
        def __init__(self, agent, needs):
            self.needs = {}
            self.calls, self.kept = ["digital_twin_get_asset"], [{"all_in_alarm": ["CP-201"]}]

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
    found = state["findings"][0]["found"]
    assert found.startswith("CP-201 is in alarm.") and '{"all_in_alarm": ["CP-201"]}' in found


async def test_facts_that_must_not_get_lost_are_kept(monkeypatch):
    """Whatever the model makes of them, the final answer sees who may not do a repair and which machines are in alarm."""
    monkeypatch.setenv("GATEWAY_TOKEN_HR", "t")
    results = {
        "digital_twin_get_asset": {"asset_id": "CP-201", "repair_certifications": ["A", "B"]},
        "databricks_find_repair_staff": {"may_repair": [], "may_not_repair": [{"name": "Jonas Eriksen"}]},
        "digital_twin_search_assets": {
            "result": {"assets": [{"asset_id": "GT-101"}], "all_in_alarm": ["CP-201"]}
        },
        "databricks_search_staff": {"result": [{"name": "Jonas Eriksen"}]},
        "databricks_get_shift_roster": {"result": [{"name": "Hannah Fitzgerald", "shift_type": "NIGHT"}]},
    }

    async def call_tool(name, _):
        return SimpleNamespace(structured_content=results[name])

    gateway = Gateway("hr")
    gateway._client = SimpleNamespace(call_tool=call_tool)
    for name in (*results, "digital_twin_search_assets"):
        await gateway.call(name, {"asset_id": "cp-201"} if "repair" in name else {})
    assert gateway.kept == [
        {
            "asked": {"asset_id": "CP-201", "certifications": ["A", "B"]},
            "may_repair": [],
            "may_not_repair": [{"name": "Jonas Eriksen"}],
        },
        {"all_in_alarm": ["CP-201"]},
        {"asked": {}, "roster": [{"name": "Hannah Fitzgerald", "shift_type": "NIGHT"}]},
    ]


async def test_the_model_cannot_choose_what_a_repair_needs(monkeypatch):
    """With only one of two certifications, somebody whose other one has expired would look qualified."""
    monkeypatch.setenv("GATEWAY_TOKEN_HR", "t")
    asked = []

    async def call_tool(_, arguments):
        asked.append(arguments)
        return SimpleNamespace(structured_content={"may_repair": []})

    needs = ["Rotating Equipment Maintenance", "Lockout Tagout"]
    gateway = Gateway("hr", {"CP-201": {"certifications": needs, "site": "South Station"}})
    gateway._client = SimpleNamespace(call_tool=call_tool)
    only_one = {"certifications": ["Rotating Equipment Maintenance"]}
    for machine in ({}, {"asset_id": None}, {"asset_id": "GT-101"}):
        with pytest.raises(ToolError, match="isn't known"):
            await gateway.call("databricks_find_repair_staff", only_one | machine)
    assert asked == [] and gateway.calls == []
    await gateway.call("databricks_find_repair_staff", only_one | {"asset_id": "cp-201"})
    assert asked[0]["certifications"] == ["Rotating Equipment Maintenance", "Lockout Tagout"]


async def test_the_model_cannot_guess_where_a_machine_is(monkeypatch):
    """It once looked for repair staff at another site, and said that nobody could be found."""
    monkeypatch.setenv("GATEWAY_TOKEN_HR", "t")
    asked = []

    async def call_tool(_, arguments):
        asked.append(arguments.get("site"))
        return SimpleNamespace(structured_content={"may_repair": []})

    gateway = Gateway("hr", {"GT-401": {"certifications": ["A"], "site": "West Station"}})
    gateway._client = SimpleNamespace(call_tool=call_tool)
    with pytest.raises(ToolError, match="GT-401 is at West Station, not at Harbor Station"):
        await gateway.call("databricks_find_repair_staff", {"asset_id": "GT-401", "site": "Harbor Station"})
    assert asked == [] and gateway.kept == []
    for site in ("West Station", " west station", None):
        await gateway.call("databricks_find_repair_staff", {"asset_id": "GT-401", "site": site})
    assert len(asked) == 3


async def test_an_agent_is_told_where_the_machine_is(monkeypatch):
    seen = []

    class FakeGateway:
        def __init__(self, agent, needs):
            self.needs, self.calls, self.kept, self.passages = needs, [], [], []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_): ...

        async def tools(self):
            return ["a tool"]

    class FakeAgent:
        async def ainvoke(self, given, _):
            seen.append(given["messages"][0]["content"])
            return {"messages": [AIMessage("Found.")]}

    monkeypatch.setattr(specialist, "Gateway", FakeGateway)
    monkeypatch.setattr(specialist, "create_agent", lambda *_, **__: FakeAgent())
    hr = supervisor.SPECIALISTS["hr"]
    await hr.work(
        "Who may repair it?", "", object(), {"GT-401": {"certifications": ["A"], "site": "West Station"}}
    )
    await hr.work("Who is on call?", "", object(), {})
    assert "GT-401 is at West Station." in seen[0] and seen[1] == "Who is on call?"


def test_the_planner_knows_who_has_work_orders():
    """With only the hr agent selected, a question about work orders was once refused."""
    assert "- hr: You look up staff and work orders." in supervisor.plan_prompt(["hr"])


async def test_steps_for_another_part_are_withheld():
    steps, passages = "Tighten to 280 Nm.", ["Replacing a drive-end bearing\nTighten to 280 Nm."]

    async def checked(part, same_part):
        class FakeModel(GenericFakeChatModel):
            def with_structured_output(self, *_, **__):
                return RunnableLambda(lambda _: Coverage(part=part, same_part=same_part))

        model = FakeModel(messages=iter([]))
        return await documents_adls_agent.only_if_covered(model, "How do I overhaul it?", passages, steps)

    withheld = await checked("gearbox", False)
    assert "No document covers" in withheld and "gearbox" in withheld and "280" not in withheld
    assert await checked("drive-end bearing", True) == steps
    assert await checked(None, False) == steps
    for machine in ("CP-201", "the compressor CP-201", "gas turbine GT-401"):
        assert await checked(machine, False) == steps  # The question names only the machine.
    assert "gearbox" in await checked("gearbox of CP-201", False)


async def test_the_hr_agent_gets_what_a_repair_needs_at_once(monkeypatch):
    """Also when the plan asks it first. But never from an agent that wasn't selected."""
    given, asked = [], []

    async def work(self, _task, _context, _model, needs, _question):
        given.append(needs)
        return "found", ["t"], needs

    class FakeGateway:
        def __init__(self, agent, needs):
            self.agent, self.needs = agent, dict(needs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_): ...

        async def call(self, _, arguments):
            asked.append((self.agent, arguments["asset_id"]))
            if arguments["asset_id"] == "CP-999":
                raise ToolError("No asset has that ID.")
            self.needs[arguments["asset_id"]] = ["A", "B"]

    monkeypatch.setattr(specialist.Specialist, "work", work)
    monkeypatch.setattr(asset_mongodb_agent, "Gateway", FakeGateway)
    for selected, needs in ((["asset", "hr"], {"CP-201": ["A", "B"]}), (["hr"], {})):
        plans = iter(
            [Plan(tasks=[Task(agent="hr", task="Who may repair cp-201 or CP-999?")]), Plan(tasks=[])]
        )

        class FakeModel(GenericFakeChatModel):
            def with_structured_output(self, *_, plans=plans, **__):
                return RunnableLambda(lambda _: next(plans))

        model = FakeModel(messages=iter([AIMessage("Done.")]))
        await build_graph(model).ainvoke({"question": "Who may repair CP-201?", "allowed": selected})
        assert given.pop() == needs
    assert asked == [("asset", "CP-201"), ("asset", "CP-999")]


async def test_what_a_repair_needs_reaches_the_next_round(monkeypatch):
    given = []

    async def work(self, _task, _context, _model, needs, _question):
        given.append((self.name, needs))
        return "found", ["t"], {"CP-201": ["A"]} if self.name == "asset" else {}

    plans = iter([Plan(tasks=[Task(agent=name, task="x")]) for name in ("asset", "hr")] + [Plan(tasks=[])])

    class FakeModel(GenericFakeChatModel):
        def with_structured_output(self, *_, **__):
            return RunnableLambda(lambda _: next(plans))

    monkeypatch.setattr(specialist.Specialist, "work", work)
    model = FakeModel(messages=iter([AIMessage("Done.")]))
    await build_graph(model).ainvoke({"question": "Who may repair CP-201?"})
    assert given == [("asset", {}), ("hr", {"CP-201": ["A"]})]


async def test_an_agent_without_tools_does_not_ask_the_model(monkeypatch):
    class FakeGateway:
        def __init__(self, agent, needs):
            self.calls = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_): ...

        async def tools(self):
            return []

    monkeypatch.setattr(specialist, "Gateway", FakeGateway)
    model = GenericFakeChatModel(messages=iter([AIMessage("Technician 402 is on call.")]))
    found, tools, _ = await hr_databricks_agent.agent.work("Who is on call?", "", model)
    assert "unavailable" in found and tools == []


STAFF = [
    {"name": name, "job_title": title, "department": department, "site": site, "manager": manager,
     "employment_type": kind}
    for name, title, department, site, manager, kind in (
        ("Marcus Reid", "Maintenance Manager", "Maintenance", "North Station", "", "EMPLOYEE"),
        ("S. Patel", "Mechanical Technician", "Maintenance", "East Station", "Marcus Reid", "EMPLOYEE"),
        ("Viktor Ilic", "Field Operator", "Operations", "East Station", "Helen Brandt", "CONTRACTOR"),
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

    assert await asked("Which certifications expire soon at south station?") == (
        "get_expiring_certifications",
        {"site": "South Station"},
    )
    name, arguments = await asked("Who is certified for lockout tagout?")
    assert name == "find_certified_staff" and arguments["certification"] == "lockout"
    assert (await asked("Who has high voltage safety?"))[1]["certification"] == "high voltage"
    assert (await asked("When does S. Patel's certification expire?"))[1]["name"] == "S. Patel"
    name, arguments = await asked("Who is on call this week?")
    assert name == "get_shift_roster" and arguments["on_call"] and arguments["days"] == 7
    assert (await asked("Who is on the night shift on 2026-12-28?"))[1] == {"start": "2026-12-28", "days": 1}
    assert await asked("Show work orders for CP-201") == ("get_work_orders", {"asset_id": "CP-201"})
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
    assert await names("Which technicians are at East Station?") == ["S. Patel"]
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
        return {"ok": 1}, ["t"], {}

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


async def test_only_the_selected_agents_work(monkeypatch):
    """Even when the model plans a task for an agent that the user left out."""
    worked, prompts = [], []

    async def work(self, *_):
        worked.append(self.name)
        return "found", ["t"], {}

    everyone = Plan(tasks=[Task(agent=name, task="x") for name in supervisor.SPECIALISTS])

    class FakeModel(GenericFakeChatModel):
        def with_structured_output(self, *_, **__):
            def plan(messages):
                prompts.append(messages[0][1])
                return everyone

            return RunnableLambda(plan)

    monkeypatch.setattr(specialist.Specialist, "work", work)
    for selected in (["hr"], ["asset", "documents"]):
        worked.clear()
        model = FakeModel(messages=iter([AIMessage("Done.")]))
        state = await build_graph(model).ainvoke({"question": "What is wrong?", "allowed": selected})
        assert set(worked) == set(selected) == {finding["agent"] for finding in state["findings"]}
    assert "- asset:" not in prompts[0] and "- hr:" not in prompts[-1]

    worked.clear()
    question = "What is wrong with CP-201, and who is on call?"
    await build_graph(None).ainvoke({"question": question, "allowed": ["hr"]})
    assert worked == ["hr"]


def test_the_answer_names_only_agents_that_the_person_may_add():
    everyone = list(supervisor.SPECIALISTS)
    assert supervisor.left_out(everyone, everyone) == ""
    for explain in (supervisor.left_out, supervisor.nothing_found):
        text = explain(["hr"], everyone)
        assert "MongoDB agent" in text and "Documents agent" in text and "Databricks agent" not in text
        assert "administrator" not in text
        text = explain(["hr"], ["hr", "asset"])
        assert "MongoDB agent" in text and "Documents agent" not in text and "administrator" in text


async def test_nothing_looked_up_is_never_an_all_clear():
    """The model isn't asked, because it once said that no sensors were past their limits."""

    class FakeModel(GenericFakeChatModel):
        def with_structured_output(self, *_, **__):
            return RunnableLambda(lambda _: Plan(tasks=[Task(agent="asset", task="x")]))

    model = FakeModel(messages=iter([AIMessage("No sensors are past their limits.")]))
    question = "Which sensors on CP-201 are past their alarm limits?"
    state = await build_graph(model).ainvoke({"question": question, "allowed": ["hr"]})
    assert "can't answer" in state["answer"] and "MongoDB agent" in state["answer"]


def test_the_service_checks_the_selection(monkeypatch):
    monkeypatch.setenv("AGENTS_API_KEY", "k" * 40)
    monkeypatch.delenv("MODEL", raising=False)
    client = TestClient(create_app())
    key = {"X-API-Key": "k" * 40}
    assert client.get("/agents").status_code == 401
    assert [a["name"] for a in client.get("/agents", headers=key).json()] == ["asset", "hr", "documents"]
    for wrong in ([], ["developer"], ["hr", "nobody"]):
        given = {"question": "Who is on call?", "agents": wrong}
        assert client.post("/ask", headers=key, json=given).status_code == 422
