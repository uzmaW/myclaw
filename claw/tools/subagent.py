"""Delegate tool: hand a self-contained task to a specialist sub-agent.

The sub-agent runs its own tool loop with a restricted tool set in its own
session, so the main conversation keeps only the finished report. On a CPU-only
box every sub-agent turn is a full model call — keep tasks small.
"""

from __future__ import annotations

from ..core import session as sessions
from ..core.subagents import CATALOG, catalog_text, effective_limits, get_sub_agent
from ..config import get_settings
from .base import ToolContext, ToolResult, tool


@tool(
    name="delegate",
    description=(
        "Hand a focused, self-contained task to a specialist sub-agent and get back a written "
        "report. Sub-agents: data_analyst (profileing, SQL, charts), forecasting_specialist "
        "(time-series projection with backtesting). Use it for work that needs several tool "
        "rounds — the report comes back as a single result. The sub-agent cannot ask the user "
        "anything, so the task must contain every detail it needs."
    ),
    parameters={
        "type": "object",
        "properties": {
            "agent": {
                "type": "string",
                "enum": sorted(CATALOG),
                "description": "Which sub-agent to run.",
            },
            "task": {
                "type": "string",
                "description": "The full task, including the file, the question and any constraints.",
            },
            "dataset": {
                "type": "string",
                "description": "Workspace path of the file to analyse, e.g. uploads/sales.csv.",
            },
            "horizon": {
                "type": "integer",
                "description": "Forecast steps, when the task asks for a projection.",
            },
        },
        "required": ["agent", "task"],
    },
    category="Delegation",
)
async def delegate(
    ctx: ToolContext,
    agent: str,
    task: str,
    dataset: str | None = None,
    horizon: int | None = None,
) -> ToolResult:
    from ..core.agent import Agent

    spec = get_sub_agent(agent)
    if spec is None:
        return ToolResult(
            f"Unknown sub-agent '{agent}'. Available: {', '.join(sorted(CATALOG))}.",
            ok=False,
        )
    if not (task or "").strip():
        return ToolResult(
            "Bad arguments for delegate: 'task' must not be empty.", ok=False
        )

    brief = task.strip()
    if dataset:
        brief += f"\n\nDataset: {dataset}"
    if horizon:
        brief += f"\nForecast horizon: {horizon} steps"

    cfg = get_settings()
    max_steps, history_messages = effective_limits(spec, cfg)
    settings = cfg.model_copy(
        update={
            "max_steps": max_steps,
            "history_messages": history_messages,
        }
    )
    sub_ctx = ToolContext(
        settings=settings,
        session_id=None,
        tenant_id=ctx.tenant_id,
        auto_approve=ctx.auto_approve,
        approver=ctx.approver,
        on_event=None,
    )
    runner = Agent(ctx=sub_ctx, system_extra=spec.system_extra)
    runner.settings = settings

    session_id = sessions.create_session(title=f"[{spec.name}] {task[:60]}")
    final_text = ""
    async for event in runner.run(brief, session_id=session_id, tools=spec.tools):
        kind = event.get("type")
        if kind == "error":
            return ToolResult(
                f"Sub-agent '{spec.name}' failed: {event.get('message', 'unknown error')}",
                ok=False,
                data={"agent": spec.name},
            )
        if kind == "done":
            final_text = event.get("text") or ""
            break

    if not final_text.strip():
        return ToolResult(
            f"Sub-agent '{spec.name}' returned no report. Available sub-agents:\n{catalog_text()}",
            ok=False,
            data={"agent": spec.name, "session_id": session_id},
        )
    return ToolResult(
        f"Report from {spec.name}:\n\n{final_text}",
        data={"agent": spec.name, "session_id": session_id},
    )
