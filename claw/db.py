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

__all__ = ["Jsonb", "connect", "query", "query_one", "execute", "fetchval", "vec"]


def vec(values: list[float] | tuple) -> list[float]:
    """Embeddings as a flat float list — psycopg renders it, SQL casts it with ::vector."""
    return [float(v) for v in values]


def connect():
    return psycopg.connect(get_settings().db_url, row_factory=dict_row, autocommit=False)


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


def query(sql_str: str, params: Sequence[Any] | dict[str, Any] | None = None) -> list[dict]:
    with tx() as conn:
        with conn.execute(sql_str, params or ()) as cur:
            return list(cur.fetchall())


def query_one(sql_str: str, params: Sequence[Any] | dict[str, Any] | None = None) -> dict | None:
    rows = query(sql_str, params)
    return rows[0] if rows else None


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
