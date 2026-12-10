"""Client tools for the standalone Stockroom sales service.

Stockroom runs as its own Cloudflare Worker with D1, Durable Objects, Queues and
Workflows. These tools keep Claw usable as a client of that service without
copying its storage or business rules into Postgres.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from .base import PRIVILEGED, ToolContext, ToolResult, tool


class StockroomError(RuntimeError):
    """Raised when Stockroom is not configured or returns an error."""


class StockroomClient:
    """Small async client for Stockroom's internal REST API."""

    def __init__(
        self,
        base_url: str,
        internal_key: str,
        company_id: str,
        user_id: str,
        role: str = "member",
        timeout: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.internal_key = internal_key
        self.company_id = company_id
        self.user_id = user_id or "local"
        self.role = role or "member"
        self.timeout = timeout
        self.transport = transport

    def _headers(self) -> dict[str, str]:
        return {
            "x-stockroom-key": self.internal_key,
            "x-stockroom-company": self.company_id,
            "x-stockroom-user": self.user_id,
            "x-stockroom-role": self.role,
        }

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(self.timeout),
            transport=self.transport,
        ) as client:
            response = await client.request(
                method,
                url,
                headers=self._headers(),
                params=params,
                json=payload,
            )
        try:
            body = response.json()
        except ValueError:
            body = {"error": response.text[:500]}
        if response.status_code >= 400:
            message = body.get("error") if isinstance(body, dict) else None
            raise StockroomError(str(message or f"HTTP {response.status_code}"))
        return body if isinstance(body, dict) else {"result": body}

    async def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        return await self.request("GET", path, params=params)

    async def post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        return await self.request("POST", path, payload=payload)


def _client(ctx: ToolContext) -> StockroomClient:
    settings = ctx.settings
    if not settings.stockroom_url or not settings.stockroom_internal_key:
        raise StockroomError(
            "Stockroom is not configured. Set CLAW_STOCKROOM_URL and "
            "CLAW_STOCKROOM_INTERNAL_KEY."
        )
    return StockroomClient(
        settings.stockroom_url,
        settings.stockroom_internal_key,
        company_id=ctx.tenant_id,
        user_id=ctx.user_id,
        role=ctx.role,
        timeout=settings.stockroom_timeout,
    )


def _result(payload: dict[str, Any]) -> ToolResult:
    return ToolResult(json.dumps(payload, indent=2), data=payload)


@tool(
    name="stockroom_summary",
    description=(
        "Read Stockroom's sales summary for the authenticated tenant. Use this "
        "before reporting on orders, targets or monthly performance."
    ),
    parameters={
        "type": "object",
        "properties": {
            "year": {"type": "integer", "minimum": 2000, "maximum": 2100},
            "months": {"type": "integer", "minimum": 1, "maximum": 36},
        },
        "required": [],
    },
    category="Stockroom",
)
async def stockroom_summary(
    ctx: ToolContext, year: int | None = None, months: int = 12
) -> ToolResult:
    params: dict[str, Any] = {"months": months}
    if year is not None:
        params["year"] = year
    return _result(await _client(ctx).get("/api/summary", params=params))


@tool(
    name="stockroom_list_orders",
    description="List recent Stockroom orders for the authenticated tenant.",
    parameters={
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20}
        },
        "required": [],
    },
    category="Stockroom",
)
async def stockroom_list_orders(ctx: ToolContext, limit: int = 20) -> ToolResult:
    return _result(await _client(ctx).get("/api/orders", params={"limit": limit}))


@tool(
    name="stockroom_create_order",
    description=(
        "Create an order in Stockroom. This writes business data for the "
        "authenticated tenant."
    ),
    risk=PRIVILEGED,
    parameters={
        "type": "object",
        "properties": {
            "customer": {"type": "string", "minLength": 1, "maxLength": 200},
            "total_cents": {"type": "integer", "minimum": 0},
            "currency": {"type": "string", "pattern": "^[A-Za-z]{3}$", "default": "USD"},
            "note": {"type": "string", "maxLength": 1000},
        },
        "required": ["customer", "total_cents"],
    },
    category="Stockroom",
)
async def stockroom_create_order(
    ctx: ToolContext,
    customer: str,
    total_cents: int,
    currency: str = "USD",
    note: str = "",
) -> ToolResult:
    return _result(
        await _client(ctx).post(
            "/api/orders",
            {
                "customer": customer,
                "totalCents": total_cents,
                "currency": currency,
                "note": note,
            },
        )
    )


@tool(
    name="stockroom_import_csv",
    description=(
        "Queue a CSV order import in Stockroom. Rows are validated individually "
        "and bad rows are reported without blocking good rows."
    ),
    risk=PRIVILEGED,
    parameters={
        "type": "object",
        "properties": {
            "csv": {
                "type": "string",
                "minLength": 1,
                "description": "CSV with customer,total_cents,currency,note,created_at columns.",
            }
        },
        "required": ["csv"],
    },
    category="Stockroom",
)
async def stockroom_import_csv(ctx: ToolContext, csv: str) -> ToolResult:
    return _result(await _client(ctx).post("/api/imports", {"csv": csv}))


@tool(
    name="stockroom_import_status",
    description="Return the progress and failed rows for a Stockroom import.",
    parameters={
        "type": "object",
        "properties": {"import_id": {"type": "string", "minLength": 1}},
        "required": ["import_id"],
    },
    category="Stockroom",
)
async def stockroom_import_status(ctx: ToolContext, import_id: str) -> ToolResult:
    return _result(await _client(ctx).get(f"/api/imports/{import_id}"))


@tool(
    name="stockroom_start_report",
    description="Start a durable Stockroom sales report for the authenticated tenant.",
    parameters={
        "type": "object",
        "properties": {
            "year": {"type": "integer", "minimum": 2000, "maximum": 2100},
            "months": {"type": "integer", "minimum": 1, "maximum": 36, "default": 12},
        },
        "required": [],
    },
    category="Stockroom",
)
async def stockroom_start_report(
    ctx: ToolContext, year: int | None = None, months: int = 12
) -> ToolResult:
    payload: dict[str, Any] = {"months": months}
    if year is not None:
        payload["year"] = year
    return _result(await _client(ctx).post("/api/reports", payload))


@tool(
    name="stockroom_report_status",
    description="Return a Stockroom sales report's status and result.",
    parameters={
        "type": "object",
        "properties": {"run_id": {"type": "string", "minLength": 1}},
        "required": ["run_id"],
    },
    category="Stockroom",
)
async def stockroom_report_status(ctx: ToolContext, run_id: str) -> ToolResult:
    return _result(await _client(ctx).get(f"/api/reports/{run_id}"))


@tool(
    name="stockroom_recent_events",
    description="List recent Stockroom business events for the authenticated tenant.",
    parameters={
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20}
        },
        "required": [],
    },
    category="Stockroom",
)
async def stockroom_recent_events(ctx: ToolContext, limit: int = 20) -> ToolResult:
    return _result(await _client(ctx).get("/api/events", params={"limit": limit}))
