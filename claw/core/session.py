"""Session + message persistence, and OpenAI-format history reconstruction."""

from __future__ import annotations

import json
from typing import Any

from ..db import execute, query, query_one


def create_session(title: str = "New session") -> int:
    row = query_one("INSERT INTO sessions (title) VALUES (%s) RETURNING id", (title,))
    assert row is not None
    return int(row["id"])


def list_sessions(limit: int = 30) -> list[dict[str, Any]]:
    return query(
        """
        SELECT s.id, s.title, s.created_at, s.updated_at, count(m.id) AS messages
        FROM sessions s LEFT JOIN messages m ON m.session_id = s.id
        GROUP BY s.id ORDER BY s.updated_at DESC LIMIT %s
        """,
        (limit,),
    )


def get_session(session_id: int) -> dict[str, Any] | None:
    return query_one("SELECT * FROM sessions WHERE id = %s", (session_id,))


def touch_session(session_id: int, title: str | None = None) -> None:
    if title:
        execute(
            "UPDATE sessions SET updated_at = now(), title = %s WHERE id = %s",
            (title[:120], session_id),
        )
    else:
        execute("UPDATE sessions SET updated_at = now() WHERE id = %s", (session_id,))


def delete_session(session_id: int) -> None:
    execute("DELETE FROM sessions WHERE id = %s", (session_id,))


def save_message(
    session_id: int,
    role: str,
    content: str | None = None,
    tool_calls: list[dict[str, Any]] | None = None,
    tool_call_id: str | None = None,
    name: str | None = None,
) -> int:
    from ..db import Jsonb

    row = query_one(
        "INSERT INTO messages (session_id, role, content, tool_calls, tool_call_id, name) "
        "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (
            session_id,
            role,
            content,
            Jsonb(tool_calls) if tool_calls else None,
            tool_call_id,
            name,
        ),
    )
    touch_session(session_id, title=None)
    return int(row["id"]) if row else 0


def get_messages(session_id: int, limit: int = 200) -> list[dict[str, Any]]:
    return query(
        "SELECT * FROM messages WHERE session_id = %s ORDER BY id DESC LIMIT %s",
        (session_id, limit),
    )


def decode_tool_calls(value: Any) -> list[dict[str, Any]] | None:
    """Normalize a ``messages.tool_calls`` value to a list of OpenAI-style calls.

    Rows written before the double-encoding fix store the JSON *text* of the
    list, so a plain string must be parsed back out.
    """
    if not value:
        return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return None
    if isinstance(value, dict):
        value = [value]
    return value if isinstance(value, list) else None


def _to_openai(row: dict[str, Any]) -> dict[str, Any] | None:
    role = row["role"]
    if role == "tool":
        return {
            "role": "tool",
            "tool_call_id": row["tool_call_id"] or "",
            "content": row["content"] or "",
            "name": row.get("name"),
        }
    if role == "assistant" and row.get("tool_calls"):
        calls = decode_tool_calls(row["tool_calls"])
        if not calls:
            return {"role": "assistant", "content": row.get("content") or ""}
        return {
            "role": "assistant",
            "content": row.get("content") or "",
            "tool_calls": calls,
        }
    if role in {"user", "assistant"}:
        return {"role": role, "content": row.get("content") or ""}
    return None


def history_for(session_id: int, limit: int = 14) -> list[dict[str, Any]]:
    """Return the most recent messages in OpenAI chat format, keeping tool pairs intact."""
    rows = list(reversed(get_messages(session_id, limit=limit + 6)))
    messages: list[dict[str, Any]] = []
    for row in rows:
        msg = _to_openai(row)
        if msg:
            messages.append(msg)
    # drop orphan tool messages at the head of the window
    while messages and messages[0]["role"] == "tool":
        messages.pop(0)
    return messages[-limit:]


def session_transcript(session_id: int) -> list[dict[str, Any]]:
    rows = get_messages(session_id, limit=500)
    rows.reverse()
    return [_to_openai(r) for r in rows if _to_openai(r)]
