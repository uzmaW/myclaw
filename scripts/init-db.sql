-- Claw base schema: sessions, messages, memories (pgvector), documents/chunks, tool log.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS sessions (
    id          BIGSERIAL PRIMARY KEY,
    title       TEXT NOT NULL DEFAULT 'New session',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS messages (
    id           BIGSERIAL PRIMARY KEY,
    session_id   BIGINT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role         TEXT NOT NULL CHECK (role IN ('system','user','assistant','tool')),
    content      TEXT,
    tool_calls   JSONB,
    tool_call_id TEXT,
    name         TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS messages_session_idx ON messages (session_id, id);

CREATE TABLE IF NOT EXISTS memories (
    id           BIGSERIAL PRIMARY KEY,
    kind         TEXT NOT NULL DEFAULT 'fact',
    content      TEXT NOT NULL,
    embedding    vector(384),
    source       TEXT,
    hits         INTEGER NOT NULL DEFAULT 0,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS memories_embedding_idx
    ON memories USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS documents (
    id          BIGSERIAL PRIMARY KEY,
    path        TEXT NOT NULL,
    filename    TEXT NOT NULL,
    kind        TEXT NOT NULL,
    size_bytes  BIGINT NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'ready',
    meta        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS documents_path_idx ON documents (path);

CREATE TABLE IF NOT EXISTS chunks (
    id           BIGSERIAL PRIMARY KEY,
    document_id  BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index  INTEGER NOT NULL,
    content      TEXT NOT NULL,
    embedding    vector(384),
    meta         JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS chunks_document_idx ON chunks (document_id, chunk_index);
CREATE INDEX IF NOT EXISTS chunks_embedding_idx
    ON chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS tool_events (
    id          BIGSERIAL PRIMARY KEY,
    session_id  BIGINT REFERENCES sessions(id) ON DELETE CASCADE,
    run_id      TEXT,
    tool        TEXT NOT NULL,
    arguments   JSONB,
    result      TEXT,
    ok          BOOLEAN NOT NULL DEFAULT true,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS tool_events_session_idx ON tool_events (session_id, id);

CREATE TABLE IF NOT EXISTS kv (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- 007: shared-schema tenant isolation for Claw's application data.
-- Apply to an existing database with:
--   docker compose exec -T db psql -U claw -d claw < scripts/migrations/007-tenancy.sql
-- The application sets app.tenant_id at connection startup. A missing setting
-- matches no rows; WITH CHECK also rejects writes for another tenant.

ALTER TABLE sessions ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'default';
ALTER TABLE messages ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'default';
ALTER TABLE memories ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'default';
ALTER TABLE documents ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'default';
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'default';
ALTER TABLE tool_events ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'default';
ALTER TABLE kv ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'default';

ALTER TABLE sessions ALTER COLUMN tenant_id SET DEFAULT coalesce(current_setting('app.tenant_id', true), 'default');
ALTER TABLE messages ALTER COLUMN tenant_id SET DEFAULT coalesce(current_setting('app.tenant_id', true), 'default');
ALTER TABLE memories ALTER COLUMN tenant_id SET DEFAULT coalesce(current_setting('app.tenant_id', true), 'default');
ALTER TABLE documents ALTER COLUMN tenant_id SET DEFAULT coalesce(current_setting('app.tenant_id', true), 'default');
ALTER TABLE chunks ALTER COLUMN tenant_id SET DEFAULT coalesce(current_setting('app.tenant_id', true), 'default');
ALTER TABLE tool_events ALTER COLUMN tenant_id SET DEFAULT coalesce(current_setting('app.tenant_id', true), 'default');
ALTER TABLE kv ALTER COLUMN tenant_id SET DEFAULT coalesce(current_setting('app.tenant_id', true), 'default');

CREATE INDEX IF NOT EXISTS sessions_tenant_idx ON sessions (tenant_id, id);
CREATE INDEX IF NOT EXISTS messages_tenant_idx ON messages (tenant_id, session_id, id);
CREATE INDEX IF NOT EXISTS memories_tenant_idx ON memories (tenant_id, id);
CREATE INDEX IF NOT EXISTS documents_tenant_idx ON documents (tenant_id, id);
CREATE INDEX IF NOT EXISTS chunks_tenant_idx ON chunks (tenant_id, document_id, chunk_index);
CREATE INDEX IF NOT EXISTS tool_events_tenant_idx ON tool_events (tenant_id, session_id, id);

-- Paths and KV keys are unique within a tenant, not across the whole service.
DROP INDEX IF EXISTS documents_path_idx;
CREATE UNIQUE INDEX documents_path_idx ON documents (tenant_id, path);
ALTER TABLE kv DROP CONSTRAINT IF EXISTS kv_pkey;
ALTER TABLE kv ADD PRIMARY KEY (tenant_id, key);

DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'sessions', 'messages', 'memories', 'documents', 'chunks', 'tool_events', 'kv'
    ]
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', table_name);
        EXECUTE format('DROP POLICY IF EXISTS claw_tenant_isolation ON %I', table_name);
        EXECUTE format(
            'CREATE POLICY claw_tenant_isolation ON %I '
            'USING (tenant_id = current_setting(''app.tenant_id'', true)) '
            'WITH CHECK (tenant_id = current_setting(''app.tenant_id'', true))',
            table_name
        );
    END LOOP;
END
$$;

-- The Docker POSTGRES_USER is a superuser and would bypass RLS. The application
-- therefore connects as this separate, non-superuser connector role.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'claw_app') THEN
        CREATE ROLE claw_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD 'claw';
    END IF;
END
$$;
ALTER ROLE claw_app NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
GRANT USAGE ON SCHEMA public TO claw_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO claw_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO claw_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO claw_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO claw_app;
