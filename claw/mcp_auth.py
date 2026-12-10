"""MCP token verification against the Claw auth Worker."""

from __future__ import annotations

import logging
import time
from urllib.parse import urlsplit

import httpx
from fastmcp.server.auth import AccessToken, TokenVerifier

logger = logging.getLogger(__name__)


class RemoteIdentityVerifier(TokenVerifier):
    """Verify a bearer token by asking the auth Worker for its identity."""

    def __init__(
        self,
        identity_url: str,
        *,
        required_scope: str = "mcp:tools",
        timeout: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        parsed = urlsplit(identity_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("identity_url must be an absolute HTTP(S) URL")
        if parsed.scheme == "http" and parsed.hostname not in {
            "localhost",
            "127.0.0.1",
            "::1",
        }:
            raise ValueError("identity_url must use HTTPS outside localhost")
        super().__init__(required_scopes=[required_scope] if required_scope else [])
        self.identity_url = identity_url
        self.timeout = timeout
        self.transport = transport

    async def verify_token(self, token: str) -> AccessToken | None:
        if not token:
            return None
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout),
                transport=self.transport,
                follow_redirects=False,
            ) as client:
                response = await client.get(
                    self.identity_url,
                    headers={
                        "authorization": f"Bearer {token}",
                        "accept": "application/json",
                    },
                )
        except httpx.HTTPError as exc:
            logger.debug("identity verification request failed: %s", type(exc).__name__)
            return None
        if response.status_code != 200:
            return None
        try:
            identity = response.json()
        except ValueError:
            return None
        if not isinstance(identity, dict):
            return None

        user_id = str(identity.get("user_id") or "")
        tenant = str(identity.get("tenant") or "")
        if not user_id or not tenant:
            return None

        raw_scopes = identity.get("scopes")
        if isinstance(raw_scopes, str):
            scopes = raw_scopes.split()
        elif isinstance(raw_scopes, list):
            scopes = [str(scope) for scope in raw_scopes]
        else:
            scopes = []
        if self.required_scopes and not set(self.required_scopes).issubset(scopes):
            return None

        expires_at = identity.get("expires_at")
        if isinstance(expires_at, (int, float)) and expires_at < time.time():
            return None

        claims = {
            **identity,
            "user_id": user_id,
            "tenant": tenant,
            "organization_id": str(identity.get("organization_id") or tenant),
            "role": str(identity.get("role") or ""),
        }
        return AccessToken(
            token=token,
            client_id=str(identity.get("client_id") or ""),
            scopes=scopes,
            expires_at=int(expires_at) if isinstance(expires_at, (int, float)) else None,
            subject=user_id,
            claims=claims,
        )
