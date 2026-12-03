"""Tenant isolation tests. The DB matrix is opt-in via CLAW_TEST_DB_URL."""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
import psycopg

from claw.config import Settings
from claw.tenancy import (
    TenantEnvelope,
    current_tenant,
    tenant_key,
    tenant_scope,
    tenant_workspace,
)
from claw.tools.base import ToolContext

TEST_DB_URL = os.getenv("CLAW_TEST_DB_URL", "")


def test_tenant_scope_restores_previous_tenant():
    assert current_tenant() == "default"
    with tenant_scope("acme"):
        assert current_tenant() == "acme"
        with tenant_scope("globex"):
            assert current_tenant() == "globex"
        assert current_tenant() == "acme"
    assert current_tenant() == "default"


def test_tenant_helpers_are_scoped_and_validated(tmp_path: Path):
    assert tenant_workspace(tmp_path, "default") == tmp_path
    assert tenant_workspace(tmp_path, "acme") == tmp_path / "tenants" / "acme"
    assert tenant_key("acme", "settings") == "tenant:acme:settings"
    assert TenantEnvelope("acme", user_id="u1", request_id="r1").tenant_id == "acme"
    with pytest.raises(ValueError):
        tenant_workspace(tmp_path, "../acme")


def test_default_workspace_cannot_enter_tenant_directory(tmp_path: Path):
    settings = Settings(workspace=tmp_path)
    default = ToolContext(settings=settings)
    acme = ToolContext(settings=settings, tenant_id="acme")
    assert acme.workspace == tmp_path / "tenants" / "acme"
    with pytest.raises(PermissionError):
        default.resolve("tenants/acme/secret.txt")


def test_db_connection_sets_tenant_before_transactions(monkeypatch):
    from claw import db

    captured = {}

    def fake_connect(*args, **kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(db.psycopg, "connect", fake_connect)
    monkeypatch.setattr(
        db, "get_settings", lambda: Settings(db_url="postgresql://test")
    )
    with tenant_scope("acme"):
        db.connect()
    assert captured["options"] == "-c app.tenant_id=acme"
    assert captured["autocommit"] is False


@pytest.mark.skipif(
    not TEST_DB_URL, reason="set CLAW_TEST_DB_URL to run the RLS matrix"
)
def test_forced_rls_cross_tenant_matrix(tmp_path: Path, monkeypatch):
    """Two tenants cannot read or write each other's rows, even without WHERE."""
    from claw import db
    from claw.core import session as sessions

    settings = Settings(db_url=TEST_DB_URL, workspace=tmp_path)
    monkeypatch.setattr(db, "get_settings", lambda: settings)
    run_id = uuid.uuid4().hex[:8]
    acme_tenant = f"acme_test_{run_id}"
    globex_tenant = f"globex_test_{run_id}"

    with tenant_scope(acme_tenant):
        acme_session = db.query_one(
            "INSERT INTO sessions (title) VALUES (%s) RETURNING id", ("acme private",)
        )["id"]
        db.execute(
            "INSERT INTO messages (session_id, role, content) VALUES (%s, 'user', %s)",
            (acme_session, "acme message"),
        )
        db.execute("INSERT INTO memories (kind, content) VALUES ('fact', 'acme fact')")
        acme_document = db.query_one(
            "INSERT INTO documents (path, filename, kind) VALUES (%s, %s, %s) RETURNING id",
            ("/tmp/acme-doc", "shared.txt", "txt"),
        )["id"]
        db.execute(
            "INSERT INTO chunks (document_id, chunk_index, content) VALUES (%s, 0, %s)",
            (acme_document, "acme chunk"),
        )
        db.execute("INSERT INTO kv (key, value) VALUES ('shared-key', 'acme')")

    with tenant_scope(globex_tenant):
        assert db.query("SELECT * FROM sessions WHERE id = %s", (acme_session,)) == []
        assert sessions.get_session(acme_session) is None
        assert (
            db.query("SELECT * FROM messages WHERE session_id = %s", (acme_session,))
            == []
        )
        assert db.query("SELECT * FROM memories WHERE content = 'acme fact'") == []
        assert db.query("SELECT * FROM documents WHERE id = %s", (acme_document,)) == []
        assert (
            db.query("SELECT * FROM chunks WHERE document_id = %s", (acme_document,))
            == []
        )
        assert db.query("SELECT * FROM kv WHERE key = 'shared-key'") == []

        # The same path/key may exist independently in another tenant.
        other_document = db.query_one(
            "INSERT INTO documents (path, filename, kind) VALUES (%s, %s, %s) RETURNING id",
            ("/tmp/acme-doc", "shared.txt", "txt"),
        )["id"]
        assert other_document != acme_document
        db.execute("INSERT INTO kv (key, value) VALUES ('shared-key', 'globex')")
        assert db.fetchval("SELECT value FROM kv WHERE key = 'shared-key'") == "globex"

        # Explicitly trying to write a row for acme fails the WITH CHECK policy.
        with pytest.raises(psycopg.Error):
            db.execute(
                "INSERT INTO sessions (title, tenant_id) VALUES ('bad', %s)",
                (acme_tenant,),
            )

        globex_session = db.query_one(
            "INSERT INTO sessions (title) VALUES ('globex private') RETURNING id"
        )["id"]
        visible = db.query("SELECT id FROM sessions")
        assert [row["id"] for row in visible] == [globex_session]

    with tenant_scope(acme_tenant):
        visible = db.query("SELECT id FROM sessions")
        assert [row["id"] for row in visible] == [acme_session]
        read_rows, columns, truncated = db.read_query("SELECT id FROM sessions")
        assert [row["id"] for row in read_rows] == [acme_session]
        assert columns == ["id"] and truncated is False
        assert db.fetchval("SELECT value FROM kv WHERE key = 'shared-key'") == "acme"
