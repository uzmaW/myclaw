"""Tool registry: JSON-schema tools, risk levels, results, execution context."""

from __future__ import annotations

import asyncio
import re
import time
import traceback
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..config import Settings, ensure_dirs, get_settings
from ..tenancy import tenant_scope, tenant_workspace

SAFE = "safe"
PRIVILEGED = "privileged"


@dataclass
class ToolContext:
    settings: Settings
    session_id: int | None = None
    run_id: str = ""
    tenant_id: str = "default"
    user_id: str = ""
    role: str = ""
    auto_approve: bool = False
    approver: Callable[[str, str, dict[str, Any]], Awaitable[bool]] | None = None
    on_event: Callable[[dict[str, Any]], Awaitable[None]] | None = None

    @property
    def workspace(self) -> Path:
        return tenant_workspace(self.settings.workspace, self.tenant_id)

    def ensure_dirs(self) -> None:
        for path in (
            self.workspace,
            self.workspace / "uploads",
            self.workspace / "outputs",
        ):
            path.mkdir(parents=True, exist_ok=True)

    def resolve(self, path: str) -> Path:
        """Resolve a user path against the workspace, rejecting escapes."""
        p = Path(path)
        if not p.is_absolute():
            p = self.workspace / p
        resolved = p.resolve()
        root = self.workspace.resolve()
        if resolved != root and root not in resolved.parents:
            raise PermissionError(f"path escapes workspace: {path}")
        relative = resolved.relative_to(root)
        if relative.parts and relative.parts[0] == "tenants":
            raise PermissionError("the tenants directory is reserved")
        return resolved

    async def emit(self, event: dict[str, Any]) -> None:
        if self.on_event:
            await self.on_event(event)

    async def request_approval(self, tool: str, args: dict[str, Any]) -> bool:
        if self.auto_approve or self.approver is None:
            return self.auto_approve
        approval_id = uuid.uuid4().hex[:12]
        await self.emit(
            {
                "type": "approval_request",
                "id": approval_id,
                "tool": tool,
                "arguments": _public_args(args),
            }
        )
        try:
            return bool(
                await asyncio.wait_for(
                    self.approver(approval_id, tool, args),
                    timeout=self.settings.approval_timeout,
                )
            )
        except (asyncio.TimeoutError, TimeoutError):
            return False


@dataclass
class ToolResult:
    output: str
    ok: bool = True
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., Any]
    risk: str = SAFE
    category: str = "Other"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


REGISTRY: dict[str, Tool] = {}


def tool(
    name: str,
    description: str,
    parameters: dict[str, Any] | None = None,
    risk: str = SAFE,
    category: str = "Other",
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def wrap(fn: Callable[..., Any]) -> Callable[..., Any]:
        REGISTRY[name] = Tool(
            name=name,
            description=description.strip(),
            parameters=parameters
            or {"type": "object", "properties": {}, "required": []},
            handler=fn,
            risk=risk,
            category=category,
        )
        return fn

    return wrap


def get_tools(names: list[str] | None = None) -> list[Tool]:
    load_all_tools()
    tools = [REGISTRY[n] for n in names] if names else list(REGISTRY.values())
    return sorted(tools, key=lambda t: t.name)


def tool_schemas(names: list[str] | None = None) -> list[dict[str, Any]]:
    return [t.schema() for t in get_tools(names)]


def _public_args(args: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for k, v in args.items():
        if isinstance(v, str) and len(v) > 400:
            out[k] = v[:400] + "…"
        else:
            out[k] = v
    return out


def _missing_name(exc: Exception) -> str:
    """Pull a file name out of a FileNotFoundError-style message."""
    candidates = [str(getattr(exc, "filename", "") or ""), str(exc)]
    for text in candidates:
        for token in reversed(re.findall(r"[\w./()\- ]+\.[\w]{1,8}", text)):
            name = Path(token.strip()).name
            if name and "/" not in name:
                return name
    return ""


def _suggest_path(exc: Exception, workspace: Path | None = None) -> str:
    """If the workspace has a file with that name, return its relative path."""
    name = _missing_name(exc)
    if not name:
        return ""
    root = workspace or get_settings().workspace
    if not root.exists():
        return ""
    lowered = name.lower()
    stem = Path(name).stem.lower()
    try:
        for path in root.rglob("*"):
            if path.is_dir() or path.name.startswith("."):
                continue
            if path.name.lower() == lowered:
                return str(path.relative_to(root))
            if stem and stem in path.stem.lower():
                return str(path.relative_to(root))
    except OSError:
        return ""
    return ""


def _hint_for(exc: Exception, workspace: Path | None = None) -> str:
    if isinstance(exc, PermissionError):
        return " | hint: pass a path inside the workspace (uploads/ or outputs/), not an absolute host path"
    if isinstance(exc, FileNotFoundError):
        suggestion = _suggest_path(exc, workspace)
        if suggestion:
            return f" | hint: the file exists at `{suggestion}` — retry with that path"
        return " | hint: run list_files first to see the available paths"
    return ""


async def call_tool(
    name: str, arguments: dict[str, Any], ctx: ToolContext
) -> ToolResult:
    load_all_tools()
    settings = ctx.settings
    entry = REGISTRY.get(name)
    if entry is None:
        return ToolResult(
            f"Unknown tool: {name}. Available: {', '.join(sorted(REGISTRY))}", ok=False
        )

    if entry.risk == PRIVILEGED and not ctx.auto_approve:
        allowed = await ctx.request_approval(name, arguments)
        if not allowed:
            return ToolResult(
                "The user denied this action. Do not retry it; explain the limitation instead.",
                ok=False,
                data={"denied": True},
            )

    started = time.perf_counter()
    try:
        with tenant_scope(ctx.tenant_id):
            ctx.ensure_dirs()
            raw = entry.handler(ctx, **arguments)
            if asyncio.iscoroutine(raw):
                raw = await raw
        if isinstance(raw, ToolResult):
            result = raw
        elif isinstance(raw, dict):
            result = ToolResult(str(raw.get("output", raw)), data=raw)
        else:
            result = ToolResult(str(raw))
    except TypeError as exc:
        result = ToolResult(f"Bad arguments for {name}: {exc}", ok=False)
    except Exception as exc:  # noqa: BLE001 - tools must never crash the agent
        detail = f"\n{traceback.format_exc(limit=3)}" if settings.debug else ""
        hint = _hint_for(exc, ctx.workspace)
        result = ToolResult(f"{name} failed: {exc}{hint}{detail}", ok=False)

    text = result.output
    limit = settings.tool_output_limit
    if len(text) > limit:
        text = text[:limit] + f"\n…[truncated {len(text) - limit} chars]"
        result.output = text

    duration = int((time.perf_counter() - started) * 1000)
    result.data.setdefault("duration_ms", duration)
    return result


_LOADED = False


def load_all_tools() -> None:
    """Import every tool module so the registry is populated (idempotent)."""
    global _LOADED
    if _LOADED:
        return
    from . import (  # noqa: F401
        data,
        database,
        exec as exec_tools,
        files,
        forecast,
        mailer,
        memory_tools,
        pdf,
        rag,
        sessions,
        stockroom,
        subagent,
    )

    _LOADED = True


__all__ = [
    "SAFE",
    "PRIVILEGED",
    "Tool",
    "ToolContext",
    "ToolResult",
    "REGISTRY",
    "tool",
    "call_tool",
    "get_tools",
    "tool_schemas",
    "load_all_tools",
    "ensure_dirs",
    "get_settings",
]
