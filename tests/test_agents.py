"""The workflow with a scripted model in place of a real one, and with the gateway replaced."""

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool

from agents import specialist, supervisor
from agents.supervisor import Plan, Task, build_graph, scripted_plan


def agents(question, findings=()):
    return [task.agent for task in scripted_plan(question, list(findings))]


def test_scripted_routing():
    assert agents("Show maintenance cost by site") == ["analytics"]
    assert agents("Which spare parts are low on stock?") == ["analytics"]
    assert agents("Which compressor is in trouble, and why?") == ["asset"]
    assert agents("How do I replace a dry gas seal?") == ["knowledge"]
    assert agents("What should I do about CP-201?") == ["asset"]
    assert agents("What should I do about K-103?") == ["asset"]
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


async def test_one_failure_keeps_the_rest(monkeypatch):
    async def work(self, *_):
        if self.name == "asset":
            raise RuntimeError("secret detail")
        return {"ok": 1}, ["t"]

    monkeypatch.setattr(specialist.Specialist, "work", work)
    state = await supervisor.build_graph(None).ainvoke({"question": "find costs"})
    assert "The asset agent failed" in state["answer"] and "secret" not in state["answer"]
    assert "ok: 1" in state["answer"]
