"""Finds out who is asking, and which agents they may use.

Programs, such as the Slack bot, send the API key and may use every agent. People who signed in on the web page send
their own Microsoft Entra ID token, and may use only the agents that their roles name, such as ask.hr.
"""

import hmac
import os
from collections.abc import Mapping
from dataclasses import dataclass

from fastapi import HTTPException, Request
from fastmcp.server.auth.providers.jwt import JWTVerifier

from .supervisor import SPECIALISTS

ROLE = "ask."


@dataclass(frozen=True)
class Caller:
    who: str
    """For the log: "key", or the person's ID in the directory. Never a name or an address."""
    may_use: tuple[str, ...]


def create_verifier(env: Mapping[str, str] = os.environ) -> JWTVerifier | None:
    tenant, app = env.get("SIGN_IN_TENANT_ID"), env.get("SIGN_IN_CLIENT_ID")
    if not tenant and not app:
        return None
    if not tenant or not app:
        raise SystemExit("Set both SIGN_IN_TENANT_ID and SIGN_IN_CLIENT_ID, or neither.")
    login = f"https://login.microsoftonline.com/{tenant}"
    return JWTVerifier(
        jwks_uri=f"{login}/discovery/v2.0/keys",
        issuer=f"{login}/v2.0",
        audience=app,
        algorithm="RS256",
        required_scopes=["ask"],
    )


class Callers:
    def __init__(self, api_key: str, verifier: JWTVerifier | None):
        self._key, self._verifier = api_key.encode(), verifier

    async def __call__(self, request: Request) -> Caller:
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if token:  # A token always limits its caller, even when the key was sent too.
            if scheme.lower() != "bearer" or not self._verifier:
                raise HTTPException(401, "Sign-in isn't set up here.")
            access = await self._verifier.verify_token(token)
            if access is None or access.expires_at is None or not access.claims.get("oid"):
                raise HTTPException(401, "Please sign in again.")
            roles = access.claims.get("roles") or []
            return Caller(access.claims["oid"], tuple(name for name in SPECIALISTS if ROLE + name in roles))
        if hmac.compare_digest(request.headers.get("X-API-Key", "").encode(), self._key):
            return Caller("key", tuple(SPECIALISTS))
        raise HTTPException(401, "Wrong or missing X-API-Key.")
