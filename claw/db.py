"""Thin Postgres access layer (psycopg3) plus vector helpers."""

from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Any, Iterator, Sequence

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .config import get_settings
from .tenancy import current_tenant, normalize_tenant

__all__ = [
    "Jsonb",
    "connect",
    "query",
    "query_one",
    "read_query",
    "execute",
    "fetchval",
    "vec",
]


def vec(values: list[float] | tuple) -> list[float]:
    """Embeddings as a flat float list — psycopg renders it, SQL casts it with ::vector."""
    return [float(v) for v in values]


def connect():
    # Set the GUC at connection startup, before any transaction begins. This is
    # what the forced RLS policies and tenant_id column defaults consult.
    tenant = normalize_tenant(current_tenant())
    return psycopg.connect(
        get_settings().db_url,
        row_factory=dict_row,
        autocommit=False,
        options=f"-c app.tenant_id={tenant}",
    )


@contextmanager
def tx() -> Iterator[psycopg.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def query(
    sql_str: str, params: Sequence[Any] | dict[str, Any] | None = None
) -> list[dict]:
    with tx() as conn:
        with conn.execute(sql_str, params or ()) as cur:
            return list(cur.fetchall())


def query_one(
    sql_str: str, params: Sequence[Any] | dict[str, Any] | None = None
) -> dict | None:
    rows = query(sql_str, params)
    return rows[0] if rows else None


def read_query(
    sql_str: str,
    params: Sequence[Any] | dict[str, Any] | None = None,
    max_rows: int = 100,
) -> tuple[list[dict], list[str], bool]:
    """Run a SELECT in a read-only transaction with a timeout and row cap.

    Returns ``(rows, columns, truncated)``. The caller still owns SQL validation;
    Postgres enforces read-only mode as a second line of defence.
    """
    settings = get_settings()
    limit = max(1, int(max_rows))
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute(
                "SELECT set_config('statement_timeout', %s, true)",
                (f"{max(1, settings.db_statement_timeout_ms)}ms",),
            )
            cur.execute(sql_str, params or ())
            if cur.description is None:
                return [], [], False
            columns = [desc.name for desc in cur.description]
            rows = cur.fetchmany(limit + 1)
            truncated = len(rows) > limit
            return list(rows[:limit]), columns, truncated
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def execute(sql_str: str, params: Sequence[Any] | dict[str, Any] | None = None) -> int:
    with tx() as conn:
        with conn.execute(sql_str, params or ()) as cur:
            return cur.rowcount or 0


def fetchval(sql_str: str, params: Sequence[Any] | dict[str, Any] | None = None) -> Any:
    row = query_one(sql_str, params)
    return next(iter(row.values())) if row else None


def to_jsonb(value: Any) -> Jsonb:
    return Jsonb(json.dumps(value, default=str))


def identifier(name: str) -> sql.Composable:
    return sql.Identifier(name)
