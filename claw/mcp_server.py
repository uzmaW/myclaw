"""MCP server exposing Claw's tools and agent over Streamable HTTP."""

from __future__ import annotations

import json
import mimetypes
from pathlib import Path
from typing import Any

from fastmcp import FastMCP
from fastmcp.apps import AppConfig, UI_MIME_TYPE, app_config_to_meta_dict
from fastmcp.resources import ResourceContent, ResourceResult
from fastmcp.server.auth import RemoteAuthProvider, StaticTokenVerifier
from fastmcp.server.dependencies import get_access_token, get_context
from fastmcp.tools import FunctionTool, ToolResult
from mcp.types import ToolAnnotations
from pydantic import AnyHttpUrl

from .config import Settings, ensure_dirs, get_settings
from .core import session as sessions
from .core.agent import Agent
from .core.skills import load_skills
from .mcp_auth import RemoteIdentityVerifier
from .mcp_ui import render_app_html
from .tenancy import normalize_tenant, tenant_scope, tenant_workspace
from .tools.base import Tool, ToolContext, call_tool, get_tools
from .tools.base import ToolResult as ClawToolResult

SERVER_NAME = "Claw"
SERVER_VERSION = "0.1.0"
APP_RESOURCE_URI = "ui://claw/app"
APP_TOOL_META = {
    "ui": app_config_to_meta_dict(
        AppConfig(resource_uri=APP_RESOURCE_URI, visibility=["model"])
    )
}

INSTRUCTIONS = """\
Claw is a local-first AI agent over a workspace of uploaded files and local services.

Use `ask_claw` for anything that needs planning, multiple steps, or synthesis across files.
Use `open_claw_app` when the user wants an interactive chat/workspace UI in an MCP Apps host.
Use the individual tools for direct access to the same services: files, tabular analysis,
PDFs, vector search, memory, forecasting, charts, email, and sub-agents.

Some tools are privileged (`run_shell`, `delete_file`, `rag_forget`) and may ask for
approval through MCP elicitation. If your client cannot elicit approval, call `ask_claw`
with `auto_approve` set to true only when the user explicitly authorised it.
"""

READ_ONLY_TOOLS = {
    "claw_identity",
    "open_claw_app",
    "db_query",
    "db_schema",
    "forecast_series",
    "list_sessions",
    "list_files",
    "list_pdf_pages",
    "pdf_tables",
    "profile_csv",
    "query_data",
    "rag_documents",
    "rag_search",
    "read_file",
    "read_pdf",
    "recall_memory",
    "session_summary",
}

DESTRUCTIVE_TOOLS = {
    "delete_file",
    "delete_session",
    "forget_memory",
    "rag_forget",
    "run_shell",
    "write_file",
}

OPEN_WORLD_TOOLS = {"send_email"}

TOOL_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "ok": {
            "type": "boolean",
            "description": "Whether the tool completed successfully.",
        },
        "output": {"type": "string", "description": "Human-readable tool output."},
        "data": {
            "type": "object",
            "description": "Optional structured details for clients and UIs.",
            "additionalProperties": True,
        },
    },
    "required": ["ok", "output"],
    "additionalProperties": True,
}

AGENT_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "ok": {
            "type": "boolean",
            "description": "Whether the agent completed successfully.",
        },
        "text": {"type": "string", "description": "The agent's final answer."},
        "session_id": {
            "type": ["integer", "null"],
            "description": "The Claw session used for this run.",
        },
        "steps": {"type": "integer", "description": "Number of agent steps completed."},
        "error": {"type": "string", "description": "Error text when ok is false."},
    },
    "required": ["ok"],
    "additionalProperties": True,
}


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


def _identity_url(settings: Settings) -> str:
    if settings.mcp_identity_url:
        return settings.mcp_identity_url
    issuer = settings.mcp_auth_issuer.rstrip("/")
    if issuer.endswith("/api/auth"):
        issuer = issuer[: -len("/api/auth")]
    return f"{issuer}/identity"


def _public_url(settings: Settings) -> str:
    return (settings.mcp_public_url or f"http://localhost:{settings.port}").rstrip("/")


def _auth_provider(
    settings: Settings,
) -> RemoteAuthProvider | StaticTokenVerifier | None:
    if settings.mcp_auth_issuer:
        scopes = [settings.mcp_required_scope] if settings.mcp_required_scope else []
        verifier = RemoteIdentityVerifier(
            _identity_url(settings),
            required_scope=settings.mcp_required_scope,
            timeout=settings.mcp_auth_timeout,
        )
        return RemoteAuthProvider(
            token_verifier=verifier,
            authorization_servers=[AnyHttpUrl(settings.mcp_auth_issuer)],
            base_url=AnyHttpUrl(_public_url(settings)),
            resource_base_url=AnyHttpUrl(_public_url(settings)),
            scopes_supported=scopes,
            required_scopes=scopes,
            resource_name="Claw MCP",
        )
    if settings.mcp_token:
        return StaticTokenVerifier(
            {
                settings.mcp_token: {
                    "client_id": "claw-mcp",
                    "scopes": ["claw"],
                    "tenant": settings.mcp_tenant,
                    "user_id": "local",
                    "role": "owner",
                }
            }
        )
    return None


def _claims_from_token() -> dict[str, Any]:
    try:
        token = get_access_token()
    except Exception:  # noqa: BLE001 - stdio/in-memory transports may have no request
        return {}
    if token is None:
        return {}
    return dict(token.claims or {})


def _tool_identity() -> dict[str, str]:
    claims = _claims_from_token()
    return {
        "tenant": normalize_tenant(str(claims.get("tenant") or "default")),
        "user_id": str(claims.get("user_id") or claims.get("sub") or ""),
        "role": str(claims.get("role") or ""),
    }


def _tenant_from_token() -> str:
    return _tool_identity()["tenant"]


def _tool_annotations(entry: Tool) -> ToolAnnotations:
    return ToolAnnotations(
        title=entry.name.replace("_", " ").title(),
        readOnlyHint=entry.name in READ_ONLY_TOOLS,
        destructiveHint=entry.name in DESTRUCTIVE_TOOLS,
        idempotentHint=entry.name in READ_ONLY_TOOLS,
        openWorldHint=entry.name in OPEN_WORLD_TOOLS,
    )


def _mcp_result(result: ClawToolResult) -> ToolResult:
    payload: dict[str, Any] = {"ok": result.ok, "output": result.output}
    if result.data:
        payload["data"] = _jsonable(result.data)
    return ToolResult(
        content=result.output,
        structured_content=payload,
        is_error=not result.ok,
    )


async def _approve(approval_id: str, tool: str, args: dict[str, Any]) -> bool:
    try:
        ctx = get_context()
        answer = await ctx.elicit(
            "Claw wants to run the privileged tool "
            f"`{tool}` with arguments:\n```json\n{json.dumps(_jsonable(args), indent=2)}\n```\n\n"
            "Approve this action?",
            response_type=bool,
            response_title="Approve",
            response_description="Allow Claw to run this tool?",
        )
    except Exception:  # noqa: BLE001 - unsupported elicitation means deny
        return False
    return answer.action == "accept" and bool(answer.data)


def create_mcp(settings: Settings | None = None) -> FastMCP:
    server_settings = settings or get_settings()
    server = FastMCP(
        SERVER_NAME,
        version=SERVER_VERSION,
        instructions=INSTRUCTIONS,
        auth=_auth_provider(server_settings),
    )

    def tool_handler(entry: Tool):
        async def handler(**arguments: Any) -> ToolResult:
            ensure_dirs(server_settings)
            identity = _tool_identity()
            ctx = ToolContext(
                settings=server_settings,
                approver=_approve,
                tenant_id=identity["tenant"],
                user_id=identity["user_id"],
                role=identity["role"],
                auto_approve=False,
            )
            return _mcp_result(await call_tool(entry.name, arguments, ctx))

        return handler

    for entry in get_tools():
        server.add_tool(
            FunctionTool(
                name=entry.name,
                description=entry.description,
                parameters=entry.parameters,
                output_schema=TOOL_OUTPUT_SCHEMA,
                annotations=_tool_annotations(entry),
                fn=tool_handler(entry),
            )
        )

    async def ask_claw(
        message: str,
        session_id: int | None = None,
        auto_approve: bool = False,
    ) -> ToolResult:
        ensure_dirs(server_settings)
        identity = _tool_identity()
        ctx = ToolContext(
            settings=server_settings,
            approver=_approve,
            tenant_id=identity["tenant"],
            user_id=identity["user_id"],
            role=identity["role"],
            auto_approve=auto_approve,
        )
        agent = Agent(ctx=ctx, auto_approve=auto_approve)
        final: dict[str, Any] | None = None
        error: str | None = None
        async for event in agent.run(message, session_id=session_id):
            if event.get("type") == "done":
                final = event
            elif event.get("type") == "error":
                error = str(event.get("message") or "agent error")

        if final is None:
            text = error or "Claw returned no answer."
            return ToolResult(
                content=text,
                structured_content={"ok": False, "error": text},
                is_error=True,
            )

        text = str(final.get("text") or "")
        return ToolResult(
            content=text,
            structured_content={
                "ok": True,
                "session_id": final.get("session_id"),
                "text": text,
                "steps": final.get("steps"),
            },
        )

    async def claw_identity() -> ToolResult:
        try:
            token = get_access_token()
        except Exception:  # noqa: BLE001
            token = None
        claims = (token.claims or {}) if token else {}
        payload = {
            "authenticated": token is not None,
            "client_id": token.client_id if token else None,
            "subject": token.subject if token else None,
            "user_id": claims.get("user_id") or claims.get("sub"),
            "role": claims.get("role"),
            "scopes": token.scopes if token else [],
            "tenant": claims.get("tenant") or "default",
            "organization_id": claims.get("organization_id") or claims.get("tenant"),
        }
        return ToolResult(
            content=json.dumps(payload, indent=2),
            structured_content={
                "ok": True,
                "output": json.dumps(payload),
                "data": payload,
            },
        )

    server.add_tool(
        FunctionTool(
            name="claw_identity",
            description=(
                "Return the authenticated MCP caller's client id, scopes, subject and tenant. "
                "Useful for debugging token scopes and tenant isolation."
            ),
            parameters={"type": "object", "properties": {}, "required": []},
            output_schema=TOOL_OUTPUT_SCHEMA,
            annotations=ToolAnnotations(
                title="Claw Identity",
                readOnlyHint=True,
                destructiveHint=False,
                idempotentHint=True,
                openWorldHint=False,
            ),
            fn=claw_identity,
        )
    )

    server.add_tool(
        FunctionTool(
            name="ask_claw",
            description=(
                "Run Claw's full agent loop on a request. Use this for multi-step tasks, "
                "questions that span several files, or when you want the agent to plan, "
                "call tools, and return a grounded final answer."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "message": {
                        "type": "string",
                        "description": "The user request or question for Claw.",
                    },
                    "session_id": {
                        "type": "integer",
                        "description": "Continue an existing Claw session instead of starting a new one.",
                    },
                    "auto_approve": {
                        "type": "boolean",
                        "default": False,
                        "description": (
                            "Automatically approve privileged tool calls. Use only when the "
                            "user has explicitly authorised this run."
                        ),
                    },
                },
                "required": ["message"],
            },
            output_schema=AGENT_OUTPUT_SCHEMA,
            annotations=ToolAnnotations(
                title="Ask Claw",
                readOnlyHint=False,
                destructiveHint=True,
                idempotentHint=False,
                openWorldHint=False,
            ),
            fn=ask_claw,
        )
    )

    async def open_claw_app() -> ToolResult:
        text = (
            "Open the Claw MCP App to chat with the agent and use workspace tools. "
            f"The UI resource is {APP_RESOURCE_URI}."
        )
        return ToolResult(
            content=text,
            structured_content={
                "ok": True,
                "output": text,
                "data": {"resource_uri": APP_RESOURCE_URI, "app": "claw"},
            },
        )

    server.add_tool(
        FunctionTool(
            name="open_claw_app",
            description=(
                "Open Claw's interactive MCP Apps workspace. Use this when the user wants "
                "a chat panel, interactive file/document tools, or a visual workspace instead "
                "of a text-only answer."
            ),
            parameters={"type": "object", "properties": {}, "required": []},
            output_schema=TOOL_OUTPUT_SCHEMA,
            annotations=ToolAnnotations(
                title="Open Claw App",
                readOnlyHint=True,
                destructiveHint=False,
                idempotentHint=True,
                openWorldHint=False,
            ),
            meta=APP_TOOL_META,
            fn=open_claw_app,
        )
    )

    _register_resources(server, server_settings)
    _register_app_resource(server)
    _register_prompts(server)

    return server


def _workspace_files(settings: Settings, root: Path | None = None) -> list[Path]:
    root = root or settings.workspace
    if not root.exists():
        return []
    return [
        path
        for path in sorted(root.rglob("*"))
        if path.is_file()
        and not any(part.startswith(".") for part in path.parts)
        and path.relative_to(root).parts[0] != "tenants"
    ]


def _register_resources(server: FastMCP, settings: Settings) -> None:
    @server.resource(
        "claw://workspace",
        name="Claw workspace",
        description="Inventory of files currently inside the Claw workspace.",
        mime_type="application/json",
    )
    def workspace_index() -> ResourceResult:
        root = tenant_workspace(settings.workspace, _tenant_from_token())
        files = _workspace_files(settings, root)
        payload = [
            {
                "path": str(path.relative_to(root)),
                "size": path.stat().st_size,
                "suffix": path.suffix.lower(),
            }
            for path in files[:500]
        ]
        return ResourceResult(
            contents=[
                ResourceContent(
                    json.dumps({"files": payload, "count": len(files)}, indent=2),
                    mime_type="application/json",
                )
            ]
        )

    @server.resource(
        "claw://workspace/{path*}",
        name="Workspace file",
        description="Read a text file from the Claw workspace by relative path.",
        mime_type="text/plain",
    )
    def workspace_file(path: str) -> ResourceResult:
        root = tenant_workspace(settings.workspace, _tenant_from_token()).resolve()
        target = (root / path).resolve()
        if target != root and root not in target.parents:
            raise ValueError(f"path escapes workspace: {path}")
        relative = target.relative_to(root)
        if relative.parts and relative.parts[0] == "tenants":
            raise ValueError("the tenants directory is reserved")
        if not target.is_file():
            raise FileNotFoundError(f"no such file in workspace: {path}")
        raw = target.read_bytes()
        mime, _ = mimetypes.guess_type(target.name)
        if mime and not (
            mime.startswith("text/") or mime in {"application/json", "application/xml"}
        ):
            raise ValueError(f"{path} is binary ({mime}); use the dedicated Claw tool")
        return ResourceResult(
            contents=[
                ResourceContent(
                    raw.decode("utf-8", errors="replace"),
                    mime_type=mime or "text/plain",
                )
            ]
        )

    @server.resource(
        "claw://sessions/{session_id}",
        name="Claw session",
        description="Transcript of a Claw chat session, in OpenAI message format.",
        mime_type="application/json",
    )
    def session_resource(session_id: int) -> ResourceResult:
        with tenant_scope(_tenant_from_token()):
            session = sessions.get_session(int(session_id))
            if session is None:
                raise ValueError(f"no such session: {session_id}")
            payload = {
                "session": {
                    "id": session["id"],
                    "title": session["title"],
                    "created_at": str(session["created_at"]),
                    "updated_at": str(session["updated_at"]),
                },
                "messages": sessions.session_transcript(int(session_id)),
            }
        return ResourceResult(
            contents=[
                ResourceContent(
                    json.dumps(payload, indent=2, default=str),
                    mime_type="application/json",
                )
            ]
        )

    @server.resource(
        "claw://skills",
        name="Claw skills",
        description="Catalog of repeatable workflows installed in Claw.",
        mime_type="text/markdown",
    )
    def skills_resource() -> ResourceResult:
        lines = ["# Claw skills", ""]
        for skill in load_skills():
            flags = " (always on)" if skill.always else ""
            lines.append(f"- **{skill.name}**{flags}: {skill.description}")
        return ResourceResult(
            contents=[
                ResourceContent("\n".join(lines) + "\n", mime_type="text/markdown")
            ]
        )

    @server.resource(
        "claw://skills/{name}",
        name="Claw skill",
        description="Full markdown workflow for one Claw skill.",
        mime_type="text/markdown",
    )
    def skill_resource(name: str) -> ResourceResult:
        for skill in load_skills():
            if skill.name == name:
                body = f"# {skill.name}\n\n{skill.description}\n\n{skill.body}\n"
                return ResourceResult(
                    contents=[ResourceContent(body, mime_type="text/markdown")]
                )
        raise ValueError(f"no such skill: {name}")


def _register_app_resource(server: FastMCP) -> None:
    @server.resource(
        APP_RESOURCE_URI,
        name="Claw MCP App",
        description="Interactive Claw chat and workspace tools rendered by an MCP Apps host.",
        mime_type=UI_MIME_TYPE,
        app=AppConfig(prefers_border=True),
    )
    def claw_app_resource() -> str:
        return render_app_html()


def _register_prompts(server: FastMCP) -> None:
    @server.prompt(
        "summarize-workspace",
        description="Ask Claw to inventory and summarise the current workspace.",
    )
    def summarize_workspace(focus: str = "the most important findings") -> str:
        return (
            "You are working inside the Claw workspace. Call list_files first. "
            "Read the relevant files with read_file, profile_csv, or read_pdf, then "
            f"summarise {focus}. Cite the file paths you used and call out gaps."
        )

    @server.prompt(
        "analyze-csv",
        description="Ask Claw to profile a CSV and answer a question about it.",
    )
    def analyze_csv(path: str, question: str = "summarise the key trends") -> str:
        return (
            f"Analyse the CSV at `{path}` using profile_csv and query_data. "
            f"Answer this question: {question}. Show the queries you ran and keep the "
            "final answer grounded in the returned rows."
        )

    @server.prompt(
        "grounded-answer",
        description="Ask Claw to answer from ingested documents and cite chunks.",
    )
    def grounded_answer(question: str) -> str:
        return (
            f"Answer this question using the knowledge base: {question}. "
            "Call rag_search first. Cite every claim with the document name and chunk id. "
            "If the retrieved passages do not support an answer, say you do not know "
            "instead of guessing."
        )

    @server.prompt(
        "ask-claw",
        description="Send a request through Claw's full agent loop.",
    )
    def ask_claw_prompt(message: str) -> str:
        return (
            f"Use the ask_claw tool with this request: {message}. "
            "Return the agent's final answer and mention any tool failures."
        )


mcp = create_mcp()
mcp_app = mcp.http_app(path="/mcp")
