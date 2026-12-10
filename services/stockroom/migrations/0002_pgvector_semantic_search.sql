-- Migration: Add pgvector extension and semantic search tables
-- Description: Enable semantic search with embeddings for documents and knowledge bases
-- Date: 2026-12-06

-- Enable pgvector extension
CREATE EXTENSION IF NOT EXISTS vector;

-- Documents table: stores source documents before chunking
CREATE TABLE IF NOT EXISTS documents (
  id TEXT PRIMARY KEY,
  company_id TEXT NOT NULL,
  title TEXT NOT NULL,
  source_type TEXT NOT NULL CHECK (source_type IN ('upload', 'skill', 'order', 'report', 'manual')),
  source_url TEXT,
  content TEXT NOT NULL,
  metadata JSONB DEFAULT '{}',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  created_by TEXT NOT NULL,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_documents_company ON documents(company_id);
CREATE INDEX idx_documents_source_type ON documents(company_id, source_type);
CREATE INDEX idx_documents_created_at ON documents(company_id, created_at DESC);

-- Document chunks table: stores chunked text with embeddings
CREATE TABLE IF NOT EXISTS document_chunks (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  company_id TEXT NOT NULL,
  chunk_index INTEGER NOT NULL,
  content TEXT NOT NULL,
  embedding vector(1536), -- OpenAI ada-002 dimensions
  token_count INTEGER NOT NULL DEFAULT 0,
  metadata JSONB DEFAULT '{}',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_chunks_document ON document_chunks(document_id);
CREATE INDEX idx_chunks_company ON document_chunks(company_id);
-- GIN index for fast similarity search
CREATE INDEX idx_chunks_embedding ON document_chunks USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);

-- Search queries table: audit log for semantic searches
CREATE TABLE IF NOT EXISTS search_queries (
  id TEXT PRIMARY KEY,
  company_id TEXT NOT NULL,
  user_id TEXT NOT NULL,
  query TEXT NOT NULL,
  query_embedding vector(1536),
  results_count INTEGER NOT NULL DEFAULT 0,
  min_similarity REAL,
  max_similarity REAL,
  search_type TEXT NOT NULL CHECK (search_type IN ('semantic', 'hybrid', 'keyword')),
  metadata JSONB DEFAULT '{}',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_search_queries_company ON search_queries(company_id, created_at DESC);
CREATE INDEX idx_search_queries_user ON search_queries(user_id, created_at DESC);

-- Document feedback table: for relevance tuning
CREATE TABLE IF NOT EXISTS document_feedback (
  id TEXT PRIMARY KEY,
  company_id TEXT NOT NULL,
  user_id TEXT NOT NULL,
  document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  chunk_id TEXT REFERENCES document_chunks(id) ON DELETE CASCADE,
  query TEXT NOT NULL,
  relevance_score INTEGER NOT NULL CHECK (relevance_score BETWEEN 1 AND 5),
  feedback_text TEXT,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_feedback_company ON document_feedback(company_id);
CREATE INDEX idx_feedback_document ON document_feedback(document_id);

-- Function to update document updated_at timestamp
CREATE OR REPLACE FUNCTION update_document_timestamp()
RETURNS TRIGGER AS $$
BEGIN
  NEW.updated_at = CURRENT_TIMESTAMP;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trigger_update_document_timestamp
BEFORE UPDATE ON documents
FOR EACH ROW
EXECUTE FUNCTION update_document_timestamp();

-- View: document statistics per company
CREATE OR REPLACE VIEW document_stats AS
SELECT 
  d.company_id,
  d.source_type,
  COUNT(DISTINCT d.id) as document_count,
  COUNT(dc.id) as chunk_count,
  COALESCE(SUM(dc.token_count), 0) as total_tokens,
  MAX(d.created_at) as last_document_created
FROM documents d
LEFT JOIN document_chunks dc ON d.id = dc.document_id
GROUP BY d.company_id, d.source_type;

-- Grant appropriate permissions (adjust based on your roles)
-- GRANT SELECT, INSERT, UPDATE, DELETE ON documents TO stockroom_app;
-- GRANT SELECT, INSERT ON document_chunks TO stockroom_app;
-- GRANT SELECT, INSERT ON search_queries TO stockroom_app;
-- GRANT SELECT, INSERT ON document_feedback TO stockroom_app;
-- GRANT SELECT ON document_stats TO stockroom_app;
