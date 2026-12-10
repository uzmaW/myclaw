"""Unit tests — no network, no model. Run inside the container: python -m pytest -q"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from claw.config import Settings
from claw.core.skills import load_skills, render_skills, select_skills
from claw.llm.client import _parse_tool_block, strip_tool_blocks
from claw.tools.base import (
    REGISTRY,
    PRIVILEGED,
    SAFE,
    ToolContext,
    load_all_tools,
    tool_schemas,
)


@pytest.fixture()
def ctx(tmp_path: Path) -> ToolContext:
    settings = Settings(workspace=tmp_path, db_url="postgresql://x:y@localhost:5/none")
    (tmp_path / "outputs").mkdir()
    return ToolContext(settings=settings, auto_approve=True)


# ---------------------------------------------------------------- path safety
def test_resolve_rejects_escape(ctx: ToolContext, tmp_path: Path):
    with pytest.raises(PermissionError):
        ctx.resolve("../../etc/passwd")
    with pytest.raises(PermissionError):
        ctx.resolve("/etc/passwd")


def test_resolve_allows_relative_and_inside(ctx: ToolContext, tmp_path: Path):
    assert ctx.resolve("uploads/a.csv") == tmp_path / "uploads" / "a.csv"
    assert ctx.resolve(str(tmp_path / "ok.txt")) == tmp_path / "ok.txt"


# ---------------------------------------------------------------- chunking
def test_chunk_text_covers_content_and_respects_size():
    from claw.tools.rag import chunk_text

    text = ("para one. " * 40 + "\n\n" + "para two. " * 40).strip()
    chunks = chunk_text(text, size=200, overlap=40)
    assert len(chunks) > 1
    assert all(len(c) <= 300 for c in chunks)
    assert chunks[0] in text and chunks[-1] in text
    assert "para two" in "".join(chunks)


def test_chunk_text_short_input_single_chunk():
    from claw.tools.rag import chunk_text

    assert chunk_text("hello", size=100) == ["hello"]
    assert chunk_text("   ") == []


# ---------------------------------------------------------------- tool registry
def test_registry_has_expected_tools_and_risks():
    load_all_tools()
    for name in (
        "list_files",
        "read_file",
        "write_file",
        "profile_csv",
        "query_data",
        "make_chart",
        "read_pdf",
        "rag_ingest",
        "rag_search",
        "remember",
        "run_python",
        "run_shell",
    ):
        assert name in REGISTRY, f"missing tool {name}"
    assert REGISTRY["run_shell"].risk == PRIVILEGED
    assert REGISTRY["delete_file"].risk == PRIVILEGED
    assert REGISTRY["profile_csv"].risk == SAFE


def test_tool_schemas_are_openai_compatible():
    load_all_tools()
    for schema in tool_schemas():
        assert schema["type"] == "function"
        fn = schema["function"]
        assert (
            fn["name"]
            and isinstance(fn["description"], str)
            and fn["description"].strip()
        )
        assert fn["parameters"]["type"] == "object"
        json.dumps(schema)


def test_all_tools_have_categories():
    load_all_tools()
    for name, tool in REGISTRY.items():
        assert hasattr(tool, "category"), f"Tool {name} missing category field"
        assert isinstance(tool.category, str) and tool.category, f"Tool {name} has invalid category"
    # Verify expected categories exist
    categories = {tool.category for tool in REGISTRY.values()}
    expected = {"Files", "Data", "PDF", "Execution", "Forecasting", "RAG", "Memory", 
                "Mail", "Database", "Sessions", "Delegation", "Stockroom"}
    assert expected.issubset(categories), f"Missing expected categories. Have: {categories}"


def test_all_skills_have_categories():
    skills = load_skills()
    for skill in skills:
        assert hasattr(skill, "category"), f"Skill {skill.name} missing category field"
        assert isinstance(skill.category, str) and skill.category, f"Skill {skill.name} has invalid category"


def test_unknown_tool_returns_error(ctx: ToolContext):
    import asyncio

    from claw.tools.base import call_tool

    res = asyncio.run(call_tool("does_not_exist", {}, ctx))
    assert res.ok is False and "Unknown tool" in res.output


# ---------------------------------------------------------------- file tools
def test_write_and_read_file_roundtrip(ctx: ToolContext):
    import asyncio

    from claw.tools.base import call_tool

    asyncio.run(
        call_tool("write_file", {"path": "outputs/hi.md", "content": "# hi"}, ctx)
    )
    out = ctx.resolve("outputs/hi.md").read_text()
    assert out == "# hi"
    res = asyncio.run(call_tool("read_file", {"path": "outputs/hi.md"}, ctx))
    assert res.ok and "# hi" in res.output


def test_read_binary_rejected(ctx: ToolContext):
    import asyncio

    from claw.tools.base import call_tool

    (ctx.settings.workspace / "blob.pdf").write_bytes(b"%PDF-1.4 \x00\x01")
    res = asyncio.run(call_tool("read_file", {"path": "blob.pdf"}, ctx))
    assert res.ok is False


# ---------------------------------------------------------------- data tools
def _sales_csv(tmp_path: Path) -> str:
    p = tmp_path / "sales.csv"
    p.write_text(
        "region,units,price\nNorth,10,5.0\nSouth,4,2.5\nNorth,6,5.0\n",
        encoding="utf-8",
    )
    return "sales.csv"


def test_profile_csv_reports_shape(ctx: ToolContext, tmp_path: Path):
    import asyncio

    from claw.tools.base import call_tool

    _sales_csv(tmp_path)
    res = asyncio.run(call_tool("profile_csv", {"path": "sales.csv"}, ctx))
    assert res.ok
    assert "3 rows" in res.output and "region" in res.output


def test_query_data_select_and_sql_guard(ctx: ToolContext, tmp_path: Path):
    import asyncio

    from claw.tools.base import call_tool

    _sales_csv(tmp_path)
    ok = asyncio.run(
        call_tool(
            "query_data",
            {
                "path": "sales.csv",
                "sql": "SELECT region, sum(units*price) AS t FROM data GROUP BY region",
            },
            ctx,
        )
    )
    assert ok.ok and "North" in ok.output
    blocked = asyncio.run(
        call_tool("query_data", {"path": "sales.csv", "sql": "DROP TABLE data"}, ctx)
    )
    assert blocked.ok is False


def test_query_data_reports_sql_error(ctx: ToolContext, tmp_path: Path):
    import asyncio

    from claw.tools.base import call_tool

    _sales_csv(tmp_path)
    res = asyncio.run(
        call_tool(
            "query_data", {"path": "sales.csv", "sql": "SELECT nope FROM data"}, ctx
        )
    )
    assert res.ok is False and "SQL error" in res.output


def test_query_data_does_not_double_limit(ctx: ToolContext, tmp_path: Path):
    import asyncio

    from claw.tools.base import call_tool

    _sales_csv(tmp_path)
    res = asyncio.run(
        call_tool(
            "query_data",
            {"path": "sales.csv", "sql": "SELECT region FROM data LIMIT 2"},
            ctx,
        )
    )
    assert res.ok, res.output


def test_query_data_injects_limit_when_missing(ctx: ToolContext, tmp_path: Path):
    import asyncio

    from claw.tools.base import call_tool

    (tmp_path / "big.csv").write_text(
        "v\n" + "\n".join(str(i) for i in range(500)), encoding="utf-8"
    )
    res = asyncio.run(
        call_tool("query_data", {"path": "big.csv", "sql": "SELECT v FROM data"}, ctx)
    )
    assert res.ok and "row(s) returned" in res.output
    assert "200" in res.output.split("(")[-1] or res.data.get("rows", 0) <= 200


# ---------------------------------------------------------------- pdf
def test_read_pdf_requires_pdf_extension(ctx: ToolContext, tmp_path: Path):
    import asyncio

    from claw.tools.base import call_tool

    (tmp_path / "doc.txt").write_text("x")
    res = asyncio.run(call_tool("read_pdf", {"path": "doc.txt"}, ctx))
    assert res.ok is False


def test_read_pdf_missing_file(ctx: ToolContext):
    import asyncio

    from claw.tools.base import call_tool

    res = asyncio.run(call_tool("read_pdf", {"path": "nope.pdf"}, ctx))
    assert res.ok is False


# ---------------------------------------------------------------- exec
def test_run_python_captures_output_and_errors(ctx: ToolContext):
    import asyncio

    from claw.tools.base import call_tool

    ok = asyncio.run(call_tool("run_python", {"code": "print(2*3)"}, ctx))
    assert ok.ok and "6" in ok.output
    bad = asyncio.run(call_tool("run_python", {"code": "1/0"}, ctx))
    assert bad.ok is False


def test_run_shell_destructive_blocked(ctx: ToolContext):
    import asyncio

    from claw.tools.base import call_tool

    res = asyncio.run(call_tool("run_shell", {"command": "rm -rf /"}, ctx))
    assert res.ok is False


# ---------------------------------------------------------------- skills
def test_skills_parse_and_always_present():
    skills = load_skills()
    names = {s.name for s in skills}
    assert {"csv-analysis", "pdf-workflow", "rag-retrieval", "tool-discipline"} <= names
    always = [s.name for s in skills if s.always]
    assert "tool-discipline" in always


def test_skill_selection_by_trigger():
    hits = {
        s.name
        for s in select_skills("analyze this csv and aggregate revenue by region")
    }
    assert "csv-analysis" in hits
    always = {s.name for s in select_skills("totally unrelated question")}
    assert "tool-discipline" in always
    assert "csv-analysis" not in always


def test_render_skills_contains_body():
    skills = [s for s in load_skills() if s.name == "csv-analysis"]
    rendered = render_skills(skills)
    assert "profile_csv" in rendered


# ---------------------------------------------------------------- tool-call fallback parsing
def test_parse_fenced_json_tool_block():
    text = (
        'Sure.\n```json\n{"name": "run_python", "arguments": {"code": "print(1)"}}\n```'
    )
    calls = _parse_tool_block(text)
    assert len(calls) == 1
    assert calls[0].name == "run_python"
    assert calls[0].args == {"code": "print(1)"}
    assert "```" not in strip_tool_blocks(text)


def test_parse_nested_arguments_wrapper():
    text = '```json\n{"name":"remember","arguments":{"arguments":{"content":"x"}}}\n```'
    calls = _parse_tool_block(text)
    assert calls[0].args == {"arguments": {"content": "x"}} or calls[0].args == {
        "content": "x"
    }


def test_no_tool_block_returns_empty():
    assert _parse_tool_block("just a normal answer, 2+2=4") == []


# ---------------------------------------------------------------- message tool_calls decoding
def test_decode_tool_calls_normalizes_shapes():
    from claw.core.session import decode_tool_calls

    calls = [
        {
            "id": "a",
            "type": "function",
            "function": {"name": "list_files", "arguments": "{}"},
        }
    ]
    assert decode_tool_calls(calls) == calls
    assert decode_tool_calls(json.dumps(calls)) == calls
    assert decode_tool_calls({"id": "a", "function": {"name": "x"}}) == [
        {"id": "a", "function": {"name": "x"}}
    ]
    assert decode_tool_calls(None) is None
    assert decode_tool_calls("") is None
    assert decode_tool_calls("not json") is None


def test_to_openai_reads_legacy_string_tool_calls():
    from claw.core.session import _to_openai

    row = {
        "role": "assistant",
        "content": "",
        "tool_calls": json.dumps(
            [{"id": "a", "function": {"name": "profile_csv", "arguments": "{}"}}]
        ),
        "tool_call_id": None,
        "name": None,
    }
    msg = _to_openai(row)
    assert msg["tool_calls"][0]["function"]["name"] == "profile_csv"


# ---------------------------------------------------------------- tool error reporting
def test_tool_failure_is_compact_with_hint(ctx: ToolContext):
    import asyncio

    from claw.tools.base import call_tool

    result = asyncio.run(call_tool("list_files", {"path": "/"}, ctx))
    assert result.ok is False
    assert "path escapes workspace" in result.output
    assert "Traceback" not in result.output
    assert "hint:" in result.output


# ---------------------------------------------------------------- mailer
def test_send_email_is_registered():
    load_all_tools()
    assert "send_email" in REGISTRY
    names = {s["function"]["name"] for s in tool_schemas()}
    assert "send_email" in names


def test_send_email_rejects_missing_recipients(ctx: ToolContext):
    import asyncio

    from claw.tools.base import call_tool

    result = asyncio.run(
        call_tool("send_email", {"subject": "hi", "body": "there"}, ctx)
    )
    assert result.ok is False
    assert "recipient" in result.output


def test_send_email_reports_missing_binary(ctx: ToolContext):
    import asyncio

    from claw.tools.base import call_tool

    ctx.settings.smtp_sender_bin = "definitely-not-a-real-mailer-binary"
    result = asyncio.run(
        call_tool(
            "send_email", {"to": "a@example.com", "subject": "hi", "body": "x"}, ctx
        )
    )
    assert result.ok is False
    assert "not found" in result.output


# ---------------------------------------------------------------- forecasting
def _write_series_csv(tmp_path: Path, values: list[float]) -> str:
    path = tmp_path / "uploads" / "series.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["month,revenue"]
    for i, value in enumerate(values):
        lines.append(f"2026-{i + 1:02d},{value}")
    path.write_text("\n".join(lines) + "\n")
    return "uploads/series.csv"


def test_forecast_series_reports_a_backtested_model(ctx: ToolContext, tmp_path: Path):
    import asyncio

    from claw.tools.base import call_tool

    values = [100.0 + 10.0 * i for i in range(24)]
    rel = _write_series_csv(tmp_path, values)
    result = asyncio.run(
        call_tool(
            "forecast_series",
            {"path": rel, "column": "revenue", "horizon": 3, "method": "auto"},
            ctx,
        )
    )
    assert result.ok is True, result.output
    assert "method=" in result.output
    assert "Backtest" in result.output
    assert "MAPE" in result.output
    # on a clean linear series drift and linear are both exact; auto may pick either
    assert result.data["method"] in {"linear", "drift"}
    forecasts = result.data["forecast"]
    assert len(forecasts) == 3
    assert forecasts[0] > values[-1]  # trending up
    assert abs(forecasts[0] - (100.0 + 10.0 * 24)) < 15.0


def test_forecast_series_handles_a_derived_metric(ctx: ToolContext, tmp_path: Path):
    import asyncio

    from claw.tools.base import call_tool

    path = tmp_path / "uploads" / "orders.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = ["units,unit_price"]
    for i in range(12):
        rows.append(f"{i + 1},{100.0 + i}")
    path.write_text("\n".join(rows) + "\n")

    result = asyncio.run(
        call_tool(
            "forecast_series",
            {
                "path": "uploads/orders.csv",
                "column": "units * unit_price",
                "horizon": 2,
            },
            ctx,
        )
    )
    assert result.ok is True, result.output
    assert result.data["method"] in {
        "naive",
        "drift",
        "linear",
        "holt",
        "seasonal_naive",
    }


def test_forecast_series_rejects_unknown_column(ctx: ToolContext, tmp_path: Path):
    import asyncio

    from claw.tools.base import call_tool

    _write_series_csv(tmp_path, [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0])
    result = asyncio.run(
        call_tool(
            "forecast_series", {"path": "uploads/series.csv", "column": "nope"}, ctx
        )
    )
    assert result.ok is False
    assert "does not exist" in result.output


# ---------------------------------------------------------------- sub-agents
def test_subagent_catalog_is_well_formed():
    from claw.core.subagents import CATALOG, catalog_text, get_sub_agent

    assert {"data_analyst", "forecasting_specialist"} <= set(CATALOG)
    for agent in CATALOG.values():
        assert agent.description
        assert agent.tools
        assert agent.max_steps >= 1
    assert get_sub_agent("DATA_ANALYST") is CATALOG["data_analyst"]
    assert get_sub_agent("nope") is None
    assert "data_analyst" in catalog_text()


def test_delegate_tool_is_registered():
    load_all_tools()
    assert "delegate" in REGISTRY
    assert "forecast_series" in REGISTRY


def test_delegate_rejects_unknown_agent(ctx: ToolContext):
    import asyncio

    from claw.tools.base import call_tool

    result = asyncio.run(
        call_tool("delegate", {"agent": "wizard", "task": "do stuff"}, ctx)
    )
    assert result.ok is False
    assert "Unknown sub-agent" in result.output


def test_subagent_limits_are_clamped_by_config():
    from dataclasses import dataclass

    from claw.core.subagents import DATA_ANALYST, FORECASTING, effective_limits

    @dataclass
    class _Cfg:
        subagent_max_steps: int
        subagent_history_messages: int

    # generous ceilings leave the specialist's own limits untouched
    assert effective_limits(DATA_ANALYST, _Cfg(8, 12)) == (DATA_ANALYST.max_steps, 4)
    assert effective_limits(FORECASTING, _Cfg(8, 12)) == (FORECASTING.max_steps, 4)
    # a tight ceiling wins over the specialist's own limit
    assert effective_limits(DATA_ANALYST, _Cfg(2, 1)) == (2, 1)
    assert effective_limits(FORECASTING, _Cfg(3, 1)) == (3, 1)
    # a ceiling of zero would make the sub-agent useless, so it floors at 1
    assert effective_limits(DATA_ANALYST, _Cfg(0, 0)) == (1, 1)


# ---------------------------------------------------------------- database tools
def test_database_tools_are_registered_read_only():
    load_all_tools()
    assert REGISTRY["db_schema"].risk == SAFE
    assert REGISTRY["db_query"].risk == SAFE
    names = {s["function"]["name"] for s in tool_schemas()}
    assert {"db_schema", "db_query"} <= names


def test_db_schema_formats_information_schema(monkeypatch, ctx: ToolContext):
    import asyncio

    from claw.tools import database
    from claw.tools.base import call_tool

    rows = [
        {
            "table_schema": "public",
            "table_name": "sessions",
            "column_name": "id",
            "data_type": "bigint",
            "is_nullable": "NO",
            "column_default": "nextval('sessions_id_seq')",
        },
        {
            "table_schema": "public",
            "table_name": "sessions",
            "column_name": "title",
            "data_type": "text",
            "is_nullable": "NO",
            "column_default": "'New session'",
        },
    ]

    def fake_read_query(sql, params=None, max_rows=100):
        assert "information_schema.columns" in sql
        return rows, list(rows[0]), False

    monkeypatch.setattr(database, "read_query", fake_read_query)
    result = asyncio.run(call_tool("db_schema", {"table": "sessions"}, ctx))
    assert result.ok is True
    assert "public.sessions" in result.output
    assert "id bigint NOT NULL" in result.output
    assert result.data["count"] == 1
    assert result.data["tables"][0]["columns"][0]["column_name"] == "id"


def test_db_query_rejects_writes_and_multiple_statements(ctx: ToolContext):
    import asyncio

    from claw.tools.base import call_tool

    for sql in (
        "DELETE FROM sessions",
        "SELECT 1; DROP TABLE sessions",
        "WITH x AS (SELECT 1) DELETE FROM sessions",
        "COPY sessions TO '/tmp/x'",
    ):
        result = asyncio.run(call_tool("db_query", {"sql": sql}, ctx))
        assert result.ok is False, sql
        assert "Refusing query" in result.output


def test_db_query_returns_structured_rows(monkeypatch, ctx: ToolContext):
    import asyncio

    from claw.tools import database
    from claw.tools.base import call_tool

    rows = [{"id": 1, "title": "demo"}]

    def fake_read_query(sql, params=None, max_rows=100):
        assert sql == "SELECT * FROM sessions"
        assert max_rows == 2
        return rows, ["id", "title"], True

    monkeypatch.setattr(database, "read_query", fake_read_query)
    result = asyncio.run(
        call_tool("db_query", {"sql": "SELECT * FROM sessions", "limit": 2}, ctx)
    )
    assert result.ok is True
    assert "demo" in result.output
    assert "[truncated to 2 rows]" in result.output
    assert result.data["columns"] == ["id", "title"]
    assert result.data["rows"] == rows
    assert result.data["truncated"] is True


# ---------------------------------------------------------------- session tools
def test_session_tools_are_registered():
    load_all_tools()
    assert REGISTRY["list_sessions"].risk == SAFE
    assert REGISTRY["session_summary"].risk == SAFE
    assert REGISTRY["create_session"].risk == SAFE
    assert REGISTRY["delete_session"].risk == PRIVILEGED


def test_list_sessions_paginates_and_returns_cursor(monkeypatch, ctx: ToolContext):
    import asyncio

    from claw.tools import sessions as session_tools
    from claw.tools.base import call_tool

    rows = [
        {
            "id": 9,
            "title": "newest",
            "created_at": "2026-01-01",
            "updated_at": "2026-01-02",
            "messages": 4,
            "tool_events": 2,
        },
        {
            "id": 8,
            "title": "older",
            "created_at": "2026-01-01",
            "updated_at": "2026-01-01",
            "messages": 1,
            "tool_events": 0,
        },
        {
            "id": 7,
            "title": "oldest",
            "created_at": "2026-01-01",
            "updated_at": "2026-01-01",
            "messages": 0,
            "tool_events": 0,
        },
    ]
    captured = {}

    def fake_query(sql, params=None):
        captured["sql"] = sql
        captured["params"] = params
        return rows

    monkeypatch.setattr(session_tools, "query", fake_query)
    result = asyncio.run(
        call_tool("list_sessions", {"limit": 2, "search": "test"}, ctx)
    )
    assert result.ok is True
    assert "newest" in result.output and "older" in result.output
    assert "oldest" not in result.output
    assert result.data["count"] == 2
    assert result.data["next_cursor"] == 8
    assert captured["params"][-1] == 3
    assert "ILIKE" in captured["sql"]


def test_session_summary_reports_totals(monkeypatch, ctx: ToolContext):
    import asyncio

    from claw.tools import sessions as session_tools
    from claw.tools.base import call_tool

    monkeypatch.setattr(
        session_tools.sessions,
        "get_session",
        lambda session_id: {
            "id": session_id,
            "title": "demo",
            "created_at": "2026-01-01",
            "updated_at": "2026-01-02",
        },
    )
    calls = {"n": 0}

    def fake_query(sql, params=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return [{"messages": 5, "tool_events": 3, "failures": 1}]
        return [{"tool": "read_file", "calls": 2, "failures": 0}]

    monkeypatch.setattr(session_tools, "query", fake_query)
    result = asyncio.run(call_tool("session_summary", {"session_id": 4}, ctx))
    assert result.ok is True
    assert "messages: 5" in result.output
    assert "read_file: 2 calls" in result.output
    assert result.data["totals"]["failures"] == 1


def test_create_and_delete_session_tools(monkeypatch, ctx: ToolContext):
    import asyncio

    from claw.tools import sessions as session_tools
    from claw.tools.base import call_tool

    monkeypatch.setattr(session_tools.sessions, "create_session", lambda title: 42)
    created = asyncio.run(call_tool("create_session", {"title": "  plan  "}, ctx))
    assert created.ok is True
    assert created.data["id"] == 42
    assert created.data["title"] == "plan"

    monkeypatch.setattr(
        session_tools.sessions, "get_session", lambda session_id: {"id": session_id}
    )
    deleted_ids = []
    monkeypatch.setattr(session_tools.sessions, "delete_session", deleted_ids.append)
    deleted = asyncio.run(call_tool("delete_session", {"session_id": 42}, ctx))
    assert deleted.ok is True
    assert deleted_ids == [42]
