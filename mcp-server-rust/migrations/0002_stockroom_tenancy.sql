-- Tenant isolation and source citations for CLAW/Stockroom RAG.
ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'local',
    ADD COLUMN IF NOT EXISTS source_path TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS chunk_index INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS documents_tenant_idx ON documents(tenant_id);
CREATE INDEX IF NOT EXISTS documents_tenant_source_idx
    ON documents(tenant_id, source_path);
