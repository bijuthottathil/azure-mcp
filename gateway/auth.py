"""Finds out which agent is calling, and what it may use."""

import hashlib
import hmac
import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from fastmcp.server.auth import AccessToken, TokenVerifier
from fastmcp.server.auth.providers.jwt import JWTVerifier
from fastmcp.tools.base import Tool

POLICY_FILE = Path(__file__).with_name("policy.toml")
MIN_TOKEN_LENGTH = 32


class ConfigError(Exception):
    """The gateway can't start with these settings. The message never contains a secret."""


@dataclass(frozen=True)
class Policy:
    tools: tuple[str, ...]
    write_tools: tuple[str, ...] = ()

    def allows(self, tool: Tool) -> bool:
        if not any(fnmatchcase(tool.name, pattern) for pattern in self.tools):
            return False
        read_only = bool(tool.annotations and tool.annotations.read_only_hint)
        return read_only or tool.name in self.write_tools


def load_policies(path: Path = POLICY_FILE) -> dict[str, Policy]:
    agents = tomllib.loads(path.read_text(encoding="utf-8"))["agents"]
    return {
        name: Policy(tuple(rules["tools"]), tuple(rules.get("write_tools", ())))
        for name, rules in agents.items()
    }


class AgentTokens(TokenVerifier):
    """One long random token for each agent, from GATEWAY_TOKEN_<AGENT>. Good enough for a proof of concept."""

    def __init__(self, tokens: Mapping[str, str]):
        super().__init__()
        self._agents = {agent: self._digest(token) for agent, token in tokens.items()}

    @staticmethod
    def _digest(token: str) -> bytes:
        return hashlib.sha256(token.encode()).digest()

    async def verify_token(self, token: str) -> AccessToken | None:
        given = self._digest(token)
        for agent, expected in self._agents.items():
            if hmac.compare_digest(given, expected):
                return AccessToken(token=token, client_id=agent, scopes=[], claims={"agent": agent})
        return None


class EntraAgents(JWTVerifier):
    """Microsoft Entra ID tokens. An app role such as agent.asset says which agent it is."""

    async def verify_token(self, token: str) -> AccessToken | None:
        access = await super().verify_token(token)
        if access is None:
            return None
        agents = [
            role.removeprefix("agent.")
            for role in access.claims.get("roles") or []
            if role.startswith("agent.")
        ]
        if len(agents) != 1:  # With two roles it isn't clear whose permissions apply.
            return None
        return access.model_copy(update={"claims": access.claims | {"agent": agents[0]}})


def create_verifier(agents: Mapping[str, Policy], env: Mapping[str, str] = os.environ) -> TokenVerifier:
    mode = env.get("AUTH_MODE", "tokens")
    if mode == "entra":
        tenant, audience = env.get("ENTRA_TENANT_ID"), env.get("ENTRA_AUDIENCE")
        if not tenant or not audience:
            raise ConfigError("AUTH_MODE=entra needs ENTRA_TENANT_ID and ENTRA_AUDIENCE.")
        login = f"https://login.microsoftonline.com/{tenant}"
        return EntraAgents(jwks_uri=f"{login}/discovery/v2.0/keys", issuer=f"{login}/v2.0", audience=audience)
    if mode != "tokens":
        raise ConfigError("AUTH_MODE must be tokens or entra.")

    names = {agent: f"GATEWAY_TOKEN_{agent.upper()}" for agent in agents}
    tokens = {agent: env[name] for agent, name in names.items() if env.get(name)}
    if not tokens:
        raise ConfigError(f"Set at least one of {', '.join(names.values())}. See scripts/setup_env.py.")
    if short := [names[agent] for agent, token in tokens.items() if len(token) < MIN_TOKEN_LENGTH]:
        raise ConfigError(f"{', '.join(short)} must have at least {MIN_TOKEN_LENGTH} characters.")
    if len(set(tokens.values())) != len(tokens):
        raise ConfigError("Each agent needs its own token.")
    return AgentTokens(tokens)
