"""Production session tools: paginated lists, summaries and explicit writes."""

from __future__ import annotations

from typing import Any

from ..core import session as sessions
from ..db import query
from .base import PRIVILEGED, ToolContext, ToolResult, tool


@tool(
    name="list_sessions",
    description=(
        "List Claw chat sessions, newest first, with message and tool-call counts. "
        "Use before_id as a cursor to page through older sessions."
    ),
    parameters={
        "type": "object",
        "properties": {
            "limit": {
                "type": "integer",
                "default": 20,
                "description": "Page size (1-50).",
            },
            "before_id": {
                "type": "integer",
                "description": "Return sessions with id lower than this cursor.",
            },
            "search": {
                "type": "string",
                "description": "Optional title substring filter.",
            },
        },
        "required": [],
    },
    category="Sessions",
)
def list_sessions(
    ctx: ToolContext,
    limit: int = 20,
    before_id: int | None = None,
    search: str | None = None,
) -> ToolResult:
    cap = min(max(int(limit), 1), 50)
    clauses = []
    params: list[Any] = []
    if before_id is not None:
        clauses.append("s.id < %s")
        params.append(int(before_id))
    if search:
        clauses.append("s.title ILIKE %s")
        params.append(f"%{search}%")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(cap + 1)
    rows = query(
        f"""
        SELECT s.id, s.title, s.created_at, s.updated_at,
               count(DISTINCT m.id) AS messages,
               count(DISTINCT t.id) AS tool_events
        FROM sessions s
        LEFT JOIN messages m ON m.session_id = s.id
        LEFT JOIN tool_events t ON t.session_id = s.id
        {where}
        GROUP BY s.id
        ORDER BY s.id DESC
        LIMIT %s
        """,
        params,
    )
    more = len(rows) > cap
    rows = rows[:cap]
    if not rows:
        return ToolResult("No sessions found.", data={"sessions": [], "count": 0})
    lines = [f"{'#':>5}  {'messages':>8}  {'tools':>5}  title"]
    for row in rows:
        lines.append(
            f"{row['id']:>5}  {row['messages']:>8}  {row['tool_events']:>5}  "
            f"{str(row['title'])[:70]}"
        )
    next_cursor = rows[-1]["id"] if more else None
    if next_cursor is not None:
        lines.append(f"\nnext_cursor: {next_cursor}")
    data = {
        "sessions": [
            {
                "id": row["id"],
                "title": row["title"],
                "messages": row["messages"],
                "tool_events": row["tool_events"],
                "created_at": str(row["created_at"]),
                "updated_at": str(row["updated_at"]),
            }
            for row in rows
        ],
        "count": len(rows),
        "next_cursor": next_cursor,
    }
    return ToolResult("\n".join(lines), data=data)


@tool(
    name="session_summary",
    description=(
        "Summarise one Claw session: message/tool counts, timestamps and the most-used tools. "
        "Use this instead of loading a full transcript when you only need activity totals."
    ),
    parameters={
        "type": "object",
        "properties": {"session_id": {"type": "integer"}},
        "required": ["session_id"],
    },
    category="Sessions",
)
def session_summary(ctx: ToolContext, session_id: int) -> ToolResult:
    session = sessions.get_session(int(session_id))
    if session is None:
        return ToolResult(f"No session #{session_id}", ok=False)
    totals = query(
        """
        SELECT
            (SELECT count(*) FROM messages WHERE session_id = %s) AS messages,
            (SELECT count(*) FROM tool_events WHERE session_id = %s) AS tool_events,
            (SELECT count(*) FROM tool_events WHERE session_id = %s AND ok = false) AS failures
        """,
        (int(session_id), int(session_id), int(session_id)),
    )[0]
    top_tools = query(
        """
        SELECT tool, count(*) AS calls,
               sum(CASE WHEN ok THEN 0 ELSE 1 END) AS failures
        FROM tool_events
        WHERE session_id = %s
        GROUP BY tool
        ORDER BY calls DESC, tool
        LIMIT 10
        """,
        (int(session_id),),
    )
    lines = [
        f"session #{session['id']} — {session['title']}",
        f"created: {session['created_at']}  updated: {session['updated_at']}",
        (
            f"messages: {totals['messages']}  tools: {totals['tool_events']}  "
            f"tool failures: {totals['failures']}"
        ),
    ]
    if top_tools:
        lines.append("")
        lines.append("top tools:")
        for row in top_tools:
            lines.append(
                f"  {row['tool']}: {row['calls']} calls, {row['failures']} failures"
            )
    data = {
        "session": {
            "id": session["id"],
            "title": session["title"],
            "created_at": str(session["created_at"]),
            "updated_at": str(session["updated_at"]),
        },
        "totals": totals,
        "top_tools": top_tools,
    }
    return ToolResult("\n".join(lines), data=data)


@tool(
    name="create_session",
    description="Create a new, empty Claw chat session and return its id.",
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string", "default": "New session"},
        },
        "required": [],
    },
    category="Sessions",
)
def create_session(ctx: ToolContext, title: str = "New session") -> ToolResult:
    clean = (title or "New session").strip()[:120] or "New session"
    session_id = sessions.create_session(title=clean)
    return ToolResult(
        f"Created session #{session_id}: {clean}",
        data={"id": session_id, "title": clean},
    )


@tool(
    name="delete_session",
    description="Delete a Claw session and all of its messages and tool events. Requires approval.",
    parameters={
        "type": "object",
        "properties": {"session_id": {"type": "integer"}},
        "required": ["session_id"],
    },
    risk=PRIVILEGED,
    category="Sessions",
)
def delete_session(ctx: ToolContext, session_id: int) -> ToolResult:
    if sessions.get_session(int(session_id)) is None:
        return ToolResult(f"No session #{session_id}", ok=False)
    sessions.delete_session(int(session_id))
    return ToolResult(f"Deleted session #{session_id}")
