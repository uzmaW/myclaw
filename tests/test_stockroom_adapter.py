"""Stockroom client tools — no network, no Worker process."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx

from claw.config import Settings
from claw.tools.base import ToolContext, call_tool
from claw.tools.stockroom import StockroomClient


def test_client_sends_tenant_identity_and_query(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/summary"
        assert request.url.params["year"] == "2026"
        assert request.url.params["months"] == "12"
        assert request.headers["x-stockroom-key"] == "secret"
        assert request.headers["x-stockroom-company"] == "acme"
        assert request.headers["x-stockroom-user"] == "user-1"
        assert request.headers["x-stockroom-role"] == "admin"
        return httpx.Response(200, json={"summary": {"totalCents": 5000}})

    client = StockroomClient(
        "https://stockroom.example",
        "secret",
        company_id="acme",
        user_id="user-1",
        role="admin",
        transport=httpx.MockTransport(handler),
    )
    payload = asyncio.run(client.get("/api/summary", {"year": 2026, "months": 12}))
    assert payload["summary"]["totalCents"] == 5000


def test_client_surfaces_api_errors():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": "Unknown company member"})

    client = StockroomClient(
        "https://stockroom.example",
        "secret",
        company_id="acme",
        user_id="user-1",
        transport=httpx.MockTransport(handler),
    )
    try:
        asyncio.run(client.get("/api/plan"))
    except Exception as exc:  # noqa: BLE001
        assert "Unknown company member" in str(exc)
    else:
        raise AssertionError("expected StockroomError")


def test_tools_fail_gracefully_when_stockroom_is_not_configured(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("CLAW_STOCKROOM_URL", raising=False)
    monkeypatch.delenv("CLAW_STOCKROOM_INTERNAL_KEY", raising=False)
    ctx = ToolContext(
        settings=Settings(workspace=tmp_path, _env_file=None),
        tenant_id="acme",
        user_id="user-1",
        role="owner",
    )
    result = asyncio.run(call_tool("stockroom_summary", {}, ctx))
    assert result.ok is False
    assert "not configured" in result.output
