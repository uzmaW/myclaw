"""Read-only Postgres introspection and query tools."""

from __future__ import annotations

import json
import re
from typing import Any

from ..db import read_query
from .base import ToolContext, ToolResult, tool

_WRITE_WORDS = re.compile(
    r"\b(insert|update|delete|drop|alter|truncate|create|grant|revoke|copy|vacuum|"
    r"merge|call|do|reindex|refresh|listen|notify|set|reset|discard|lock)\b",
    re.IGNORECASE,
)


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


def _validate_readonly(sql: str) -> str:
    text = sql.strip()
    if not text:
        raise ValueError("SQL is empty")
    if not re.match(r"^(select|with)\b", text, re.IGNORECASE):
        raise ValueError("Only SELECT and WITH queries are allowed")
    if ";" in text.rstrip(";").strip():
        raise ValueError("Only one statement is allowed")
    if _WRITE_WORDS.search(text):
        raise ValueError("Query contains a write/administration keyword")
    return text


@tool(
    name="db_schema",
    description=(
        "Inspect the Claw Postgres schema: tables and columns available for db_query. "
        "Use this before writing SQL against the application database."
    ),
    parameters={
        "type": "object",
        "properties": {
            "table": {
                "type": "string",
                "description": "Optional table-name filter (substring match).",
            }
        },
        "required": [],
    },
    category="Database",
)
def db_schema(ctx: ToolContext, table: str | None = None) -> ToolResult:
    clause = ""
    params: list[Any] = []
    if table:
        clause = "AND table_name ILIKE %s"
        params.append(f"%{table}%")
    try:
        rows, _, _ = read_query(
            f"""
            SELECT table_schema, table_name, column_name, data_type,
                   is_nullable, column_default
            FROM information_schema.columns
            WHERE table_schema NOT IN ('pg_catalog', 'information_schema') {clause}
            ORDER BY table_schema, table_name, ordinal_position
            """,
            params,
            max_rows=500,
        )
    except Exception as exc:  # noqa: BLE001
        return ToolResult(f"Could not inspect the database: {exc}", ok=False)

    if not rows:
        return ToolResult("No tables found (or no match for that filter).", ok=False)

    tables: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        key = (str(row["table_schema"]), str(row["table_name"]))
        tables.setdefault(key, []).append(row)
    lines = []
    for (schema, name), columns in tables.items():
        lines.append(f"{schema}.{name}")
        for column in columns:
            nullable = "" if column["is_nullable"] == "YES" else " NOT NULL"
            default = (
                f" default {column['column_default']}"
                if column["column_default"]
                else ""
            )
            lines.append(
                f"  {column['column_name']} {column['data_type']}{nullable}{default}"
            )
        lines.append("")
    data = {
        "tables": [
            {
                "schema": schema,
                "name": name,
                "columns": _jsonable(columns),
            }
            for (schema, name), columns in tables.items()
        ],
        "count": len(tables),
    }
    return ToolResult("\n".join(lines).strip(), data=data)


@tool(
    name="db_query",
    description=(
        "Run a read-only SELECT/WITH query against the Claw application database "
        "(sessions, messages, memories, documents, chunks, tool_events, kv). "
        "Queries run in a read-only transaction with a timeout and a row cap; use db_schema first."
    ),
    parameters={
        "type": "object",
        "properties": {
            "sql": {"type": "string", "description": "A single SELECT or WITH query."},
            "limit": {
                "type": "integer",
                "default": 100,
                "description": "Maximum rows to return (1-500).",
            },
        },
        "required": ["sql"],
    },
    category="Database",
)
def db_query(ctx: ToolContext, sql: str, limit: int = 100) -> ToolResult:
    try:
        statement = _validate_readonly(sql)
    except ValueError as exc:
        return ToolResult(f"Refusing query: {exc}", ok=False)

    cap = min(max(int(limit), 1), 500)
    try:
        rows, columns, truncated = read_query(statement, max_rows=cap)
    except Exception as exc:  # noqa: BLE001
        return ToolResult(f"Database query failed: {exc}", ok=False)

    if not rows:
        return ToolResult(
            "Query returned no rows.",
            data={"columns": columns, "rows": [], "count": 0, "truncated": False},
        )

    output = json.dumps(rows, indent=2, default=str)
    if truncated:
        output += f"\n\n[truncated to {cap} rows]"
    return ToolResult(
        output,
        data={
            "columns": columns,
            "rows": _jsonable(rows),
            "count": len(rows),
            "truncated": truncated,
        },
    )
