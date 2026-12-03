"""MCP server exposing Claw's tools and agent over Streamable HTTP."""

from __future__ import annotations

import json
from typing import Any

from fastmcp import FastMCP
from fastmcp.server.dependencies import get_context
from fastmcp.tools import FunctionTool, ToolResult
from mcp.types import ToolAnnotations

from .config import Settings, ensure_dirs, get_settings
from .core.agent import Agent
from .tools.base import Tool, ToolContext, call_tool, get_tools
from .tools.base import ToolResult as ClawToolResult

SERVER_NAME = "Claw"
SERVER_VERSION = "0.1.0"

INSTRUCTIONS = """\
Claw is a local-first AI agent over a workspace of uploaded files and local services.

Use `ask_claw` for anything that needs planning, multiple steps, or synthesis across files.
Use the individual tools for direct access to the same services: files, tabular analysis,
PDFs, vector search, memory, forecasting, charts, email, and sub-agents.

Some tools are privileged (`run_shell`, `delete_file`, `rag_forget`) and may ask for
approval through MCP elicitation. If your client cannot elicit approval, call `ask_claw`
with `auto_approve` set to true only when the user explicitly authorised it.
"""

READ_ONLY_TOOLS = {
    "forecast_series",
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
}

DESTRUCTIVE_TOOLS = {
    "delete_file",
    "forget_memory",
    "rag_forget",
    "run_shell",
    "write_file",
}

OPEN_WORLD_TOOLS = {"send_email"}

TOOL_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "ok": {"type": "boolean", "description": "Whether the tool completed successfully."},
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
        "ok": {"type": "boolean", "description": "Whether the agent completed successfully."},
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
    )

    def tool_handler(entry: Tool):
        async def handler(**arguments: Any) -> ToolResult:
            ensure_dirs(server_settings)
            ctx = ToolContext(
                settings=server_settings,
                approver=_approve,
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
        ctx = ToolContext(
            settings=server_settings,
            approver=_approve,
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

    return server


mcp = create_mcp()
mcp_app = mcp.http_app(path="/")
