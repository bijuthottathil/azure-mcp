"""Who may use which agents, with tokens signed by a test key in place of Microsoft's."""

import pytest
from fastapi.testclient import TestClient
from fastmcp.server.auth.providers.jwt import JWTVerifier, RSAKeyPair

from agents import main, specialist, users

KEY, APP, ISSUER = "k" * 40, "the-app", "https://login.microsoftonline.com/the-tenant/v2.0"
PAIR, OTHER = RSAKeyPair.generate(), RSAKeyPair.generate()


def token(*roles, pair=PAIR, scope="ask", audience=APP, issuer=ISSUER, lasts=600, **more):
    claims = {"oid": "person-1", "roles": list(roles), "scp": scope} | more
    return pair.create_token(
        issuer=issuer, audience=audience, expires_in_seconds=lasts, additional_claims=claims
    )


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("AGENTS_API_KEY", KEY)
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.setattr(
        main,
        "create_verifier",
        lambda: JWTVerifier(
            public_key=PAIR.public_key,
            issuer=ISSUER,
            audience=APP,
            algorithm="RS256",
            required_scopes=["ask"],
        ),
    )

    async def work(self, *_):
        return "found", ["t"]

    monkeypatch.setattr(specialist.Specialist, "work", work)
    return TestClient(main.create_app())


def as_person(*roles, **more):
    return {"Authorization": f"Bearer {token(*roles, **more)}"}


def names(client, headers):
    return [agent["name"] for agent in client.get("/agents", headers=headers).json()]


def ask(client, headers, agents=None):
    question = {"question": "What is wrong with CP-201, and who is on call?", "agents": agents}
    return client.post("/ask", headers=headers, json=question)


def test_people_see_and_use_only_their_agents(client):
    hr = as_person("ask.hr", "ask.everything", "agent.asset", "asset")
    assert names(client, hr) == ["hr"]
    assert names(client, as_person("ask.asset", "ask.documents")) == ["asset", "documents"]
    assert ask(client, hr, ["hr"]).status_code == 200
    for refused in (["asset"], ["hr", "asset"]):
        assert ask(client, hr, refused).status_code == 403
    assert {step["agent"] for step in ask(client, hr).json()["steps"]} == {"hr"}  # Not all three.


def test_a_person_without_roles_gets_nothing(client):
    assert names(client, as_person()) == []
    assert ask(client, as_person()).status_code == 403


def test_the_key_still_opens_every_agent(client):
    assert names(client, {"X-API-Key": KEY}) == ["asset", "hr", "documents"]
    assert ask(client, {"X-API-Key": KEY}).status_code == 200
    # A person's token limits them, even next to the key.
    assert ask(client, {"X-API-Key": KEY} | as_person("ask.hr"), ["asset"]).status_code == 403


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-API-Key": "wrong"},
        {"Authorization": "Bearer nonsense"},
        {"X-API-Key": KEY, "Authorization": "Bearer nonsense"},
        as_person("ask.hr", pair=OTHER),
        as_person("ask.hr", audience="another-app"),
        as_person("ask.hr", issuer="https://login.microsoftonline.com/another-tenant/v2.0"),
        as_person("ask.hr", scope="other"),
        as_person("ask.hr", lasts=-60),
        as_person("ask.hr", oid=""),
    ],
)
def test_nobody_else_gets_in(client, headers):
    assert client.get("/agents", headers=headers).status_code == 401
    assert ask(client, headers, ["hr"]).status_code == 401


def test_settings():
    assert users.create_verifier({}) is None
    with pytest.raises(SystemExit):
        users.create_verifier({"SIGN_IN_TENANT_ID": "t"})
    made = users.create_verifier({"SIGN_IN_TENANT_ID": "t", "SIGN_IN_CLIENT_ID": "a"})
    assert made.issuer == "https://login.microsoftonline.com/t/v2.0" and made.audience == "a"


def test_a_token_is_refused_when_sign_in_is_not_set_up(monkeypatch):
    monkeypatch.setenv("AGENTS_API_KEY", KEY)
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.setattr(main, "create_verifier", lambda: None)
    assert TestClient(main.create_app()).get("/agents", headers=as_person("ask.hr")).status_code == 401
