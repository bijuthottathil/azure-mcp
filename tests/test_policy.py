"""Access control, without any database."""

from fnmatch import fnmatchcase

import pytest
from fastmcp.server.auth.providers.jwt import RSAKeyPair
from fastmcp.tools.base import Tool
from mcp_types import ToolAnnotations

from gateway.auth import AgentTokens, ConfigError, EntraAgents, Policy, create_verifier, load_policies
from gateway.registry import SERVERS


def tool(name: str, read_only: bool | None) -> Tool:
    def nothing() -> None: ...

    notes = None if read_only is None else ToolAnnotations(read_only_hint=read_only)
    return Tool.from_function(nothing, name=name, annotations=notes)


def test_writing_needs_the_tool_named_in_full():
    everything = Policy(("*",))
    assert everything.allows(tool("db_read", True))
    assert not everything.allows(tool("db_write", False))
    assert not everything.allows(tool("db_unmarked", None))
    assert Policy(("db_*",), ("db_write",)).allows(tool("db_write", False))


async def test_every_tool_is_marked_read_only():
    for server in SERVERS.values():
        tools = await server.list_tools()
        assert len(tools) >= 3
        assert all(t.annotations.read_only_hint for t in tools)


async def test_only_hr_and_the_developer_see_staff():
    staff = {
        "search_staff",
        "get_leave_requests",
        "get_shift_roster",
        "find_certified_staff",
        "get_expiring_certifications",
        "find_repair_staff",
        "get_work_orders",
    }
    tools = {t.name: t for t in await SERVERS["databricks"].list_tools()}
    assert staff <= set(tools)
    for agent, policy in load_policies().items():
        seen = {n for n in tools if policy.allows(tool(f"databricks_{n}", True))}
        assert seen & staff == (staff if agent in ("hr", "developer") else set())
        assert agent != "hr" or seen == staff


async def test_every_policy_names_tools_that_exist():
    names = {f"{server}_{t.name}" for server, s in SERVERS.items() for t in await s.list_tools()}
    for policy in load_policies().values():
        assert all(any(fnmatchcase(name, pattern) for name in names) for pattern in policy.tools)


async def test_tokens_name_the_agent():
    verifier = AgentTokens({"asset": "a" * 40, "hr": "b" * 40})
    assert (await verifier.verify_token("b" * 40)).claims["agent"] == "hr"
    assert await verifier.verify_token("c" * 40) is None


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"AUTH_MODE": "none"},
        {"AUTH_MODE": "entra"},
        {"GATEWAY_TOKEN_ASSET": "short"},
        {"GATEWAY_TOKEN_ASSET": "a" * 40, "GATEWAY_TOKEN_HR": "a" * 40},
    ],
)
def test_the_gateway_refuses_unsafe_settings(env):
    with pytest.raises(ConfigError):
        create_verifier(load_policies(), env)


async def test_entra_tokens():
    """Checked with our own key. Real tokens from Microsoft have not been tried."""
    keys, issuer = RSAKeyPair.generate(), "https://login.example.com/v2.0"
    verifier = EntraAgents(public_key=keys.public_key, issuer=issuer, audience="gateway")

    async def agent(roles, audience="gateway", signer=keys, seconds=600):
        token = signer.create_token(
            issuer=issuer, audience=audience, expires_in_seconds=seconds, additional_claims={"roles": roles}
        )
        access = await verifier.verify_token(token)
        return access and access.claims["agent"]

    assert await agent(["agent.asset", "other"]) == "asset"
    assert await agent([]) is None
    assert await agent(["agent.asset", "agent.hr"]) is None
    assert await agent(["agent.asset"], audience="another-app") is None
    assert await agent(["agent.asset"], signer=RSAKeyPair.generate()) is None
    assert await agent(["agent.asset"], seconds=-600) is None
