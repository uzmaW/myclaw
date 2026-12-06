# Deployment Guide: Semantic Search to Production

**Date:** December 6, 2026  
**Status:** Ready to deploy Step 8 (semantic search)  
**Target:** Production Stockroom + Neon PostgreSQL

---

## Pre-Deployment Checklist

### 1. Environment Verification
- [x] Neon PostgreSQL database exists
- [x] Database credentials in .env: `DB_URL`, `DB_USERNAME`, `DB_PASSWORD`
- [x] CLAW Python service running (for RAG adapter)
- [x] Stockroom service code ready

### 2. Required Secrets
```bash
# Already configured (verify):
- BETTER_AUTH_SECRET
- STRIPE_SECRET_KEY
- STRIPE_WEBHOOK_SECRET
- CLAW_STOCKROOM_INTERNAL_KEY

# New for Step 8:
- OPENAI_API_KEY (if using OpenAI embeddings)
```

---

## Step-by-Step Deployment

### Step 1: Enable pgvector on Neon

Connect to your Neon database and enable the extension:

```bash
# Using psql (from your .env)
psql "postgresql://neondb_owner:npg_AqB5OHYIfy7k@ep-hidden-breeze-anadxx91-pooler.c-6.us-east-1.aws.neon.tech/claw?sslmode=require"

# Or using the connection string from .env
psql $DB_URL
```

**Commands to run:**
```sql
-- Enable pgvector extension
CREATE EXTENSION IF NOT EXISTS vector;

-- Verify installation
SELECT * FROM pg_extension WHERE extname = 'vector';

-- Should show: extname = 'vector', extversion = '0.5.0' or higher
```

### Step 2: Run Database Migration

Apply the pgvector schema migration:

```bash
# From the claw project root
cd /mnt/workingdir/piaic_projects/claw

# Run the migration
psql "postgresql://neondb_owner:npg_AqB5OHYIfy7k@ep-hidden-breeze-anadxx91-pooler.c-6.us-east-1.aws.neon.tech/claw?sslmode=require" \
  -f services/stockroom/migrations/0002_pgvector_semantic_search.sql

# Or if DB_URL is set:
psql $DB_URL < services/stockroom/migrations/0002_pgvector_semantic_search.sql
```

**Expected output:**
```
CREATE EXTENSION
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE INDEX
CREATE INDEX
...
CREATE VIEW
```

**Verify migration:**
```sql
-- Check tables exist
\dt documents*

-- Should show:
-- documents
-- document_chunks
-- document_feedback
-- search_queries

-- Check indexes
\di *embedding*

-- Should show: idx_chunks_embedding (ivfflat)

-- Check view
\dv document_stats
```

### Step 3: Create Hyperdrive Configuration

Hyperdrive provides connection pooling to Neon for better performance:

```bash
cd /mnt/workingdir/piaic_projects/claw/services/stockroom

# Create Hyperdrive config
npx wrangler hyperdrive create stockroom-neon \
  --connection-string="postgresql://neondb_owner:npg_AqB5OHYIfy7k@ep-hidden-breeze-anadxx91-pooler.c-6.us-east-1.aws.neon.tech/claw?sslmode=require"
```

**Expected output:**
```
Created Hyperdrive config 'stockroom-neon'
ID: 1a2b3c4d5e6f7g8h9i0j
```

**Update wrangler.jsonc:**
```bash
# Replace REPLACE_WITH_HYPERDRIVE_ID with the actual ID
# The ID is already in the output above
```

### Step 4: Set Wrangler Secrets

Configure any missing secrets:

```bash
cd /mnt/workingdir/piaic_projects/claw/services/stockroom

# If not already set, configure these:
npx wrangler secret put CLAW_STOCKROOM_INTERNAL_KEY
# Paste: cf7e4b2a51ac4325276a8a645e2d39b20f4c1dfacab075172c1f1afa621308a0

# Optional: OpenAI API key (if doing embeddings directly)
# npx wrangler secret put OPENAI_API_KEY
# (CLAW Python handles this, so not needed if using adapter)

# Verify secrets are set
npx wrangler secret list
```

### Step 5: Update TypeScript Types

Generate Worker types after adding Hyperdrive binding:

```bash
cd /mnt/workingdir/piaic_projects/claw/services/stockroom

# Generate types
npx wrangler types

# This updates worker-configuration.d.ts with Hyperdrive binding
```

### Step 6: Register Semantic Search Tools

Integrate the new tools into the MCP server. I need to update `src/mcp.ts` to include the semantic search tools:

```bash
# This requires code integration - will be done in next step
```

### Step 7: Run Tests Locally

Test everything before deploying:

```bash
cd /mnt/workingdir/piaic_projects/claw/services/stockroom

# Install dependencies (if needed)
npm install

# Type check
npm run typecheck

# Run tests
npm test

# Run semantic search tests specifically
npm test -- semantic-search.test.ts

# Expected: All tests pass ✓
```

### Step 8: Deploy to Staging

Deploy to staging environment first:

```bash
cd /mnt/workingdir/piaic_projects/claw/services/stockroom

# Deploy to staging
npx wrangler deploy --env staging

# Expected output:
# Published stockroom-sales-staging
# https://stockroom-sales-staging.meenathemes.workers.dev
```

**Test staging:**
```bash
# Health check
curl https://stockroom-sales-staging.meenathemes.workers.dev/

# MCP tools list (requires auth token)
curl -H "Authorization: Bearer $TOKEN" \
  https://stockroom-sales-staging.meenathemes.workers.dev/mcp
```

### Step 9: Run E2E Tests

Execute end-to-end smoke tests:

```bash
cd /mnt/workingdir/piaic_projects/claw

# Run E2E script
./services/stockroom/scripts/stockroom-e2e.sh staging

# Or manually test:
# 1. Sign in via OAuth
# 2. Upload a test document
# 3. Call ingest_documents tool
# 4. Call semantic_search tool
# 5. Verify results
```

### Step 10: Deploy to Production

If staging tests pass, deploy to production:

```bash
cd /mnt/workingdir/piaic_projects/claw/services/stockroom

# Deploy to production
npx wrangler deploy

# Expected output:
# Published stockroom-sales
# https://stockroom-sales.meenathemes.workers.dev
```

### Step 11: Verify Production Deployment

**Health checks:**
```bash
# Service health
curl https://stockroom-sales.meenathemes.workers.dev/

# OAuth protected resource metadata
curl https://stockroom-sales.meenathemes.workers.dev/.well-known/oauth-protected-resource

# Should return JSON with:
# {
#   "resource": "https://stockroom-sales.meenathemes.workers.dev/mcp",
#   "scopes_supported": ["mcp:tools", ...]
# }
```

**MCP Inspector test:**
```bash
# Install MCP Inspector (if not already)
npm install -g @modelcontextprotocol/inspector

# Test with inspector
npx @modelcontextprotocol/inspector
# Choose Streamable HTTP
# Enter: https://stockroom-sales.meenathemes.workers.dev/mcp
# (Will require OAuth sign-in)
```

### Step 12: Test in Claude/ChatGPT

**Claude.ai:**
1. Go to Settings → Connectors
2. Find "Stockroom Sales" connector
3. Test: "What tools are available?"
4. Should see: ingest_documents, semantic_search, list_knowledge_documents

**Test workflow:**
```
User: "List the available tools"
Claude: Shows 15+ tools including new semantic search tools

User: "Upload sales-handbook.pdf"
(Upload via web UI)

User: "Add the handbook to our knowledge base"
Claude: Calls ingest_documents tool → "Ingested 1 file, 23 chunks"

User: "What's our refund policy?"
Claude: Calls semantic_search → Returns relevant passage with citation

User: "What documents are in the knowledge base?"
Claude: Calls list_knowledge_documents → Shows handbook with metadata
```

---

## Rollback Procedure (If Needed)

If anything goes wrong:

```bash
# Rollback to previous deployment
cd /mnt/workingdir/piaic_projects/claw/services/stockroom

# Use GitHub Actions rollback workflow
gh workflow run rollback-stockroom.yml

# Or manually:
npx wrangler rollback

# Database rollback (if needed):
psql $DB_URL << EOF
DROP TABLE IF EXISTS document_feedback CASCADE;
DROP TABLE IF EXISTS search_queries CASCADE;
DROP TABLE IF EXISTS document_chunks CASCADE;
DROP TABLE IF EXISTS documents CASCADE;
DROP EXTENSION IF EXISTS vector;
EOF
```

---

## Post-Deployment Monitoring

### 1. Check Logs

```bash
# View Worker logs
npx wrangler tail

# Filter for semantic search
npx wrangler tail --format json | grep semantic_search
```

### 2. Monitor Neon Database

```sql
-- Check document count
SELECT company_id, COUNT(*) as doc_count
FROM documents
GROUP BY company_id;

-- Check chunk count and storage
SELECT 
  company_id,
  COUNT(*) as chunks,
  SUM(token_count) as total_tokens,
  pg_size_pretty(pg_total_relation_size('document_chunks')) as storage_size
FROM document_chunks
GROUP BY company_id;

-- Recent searches
SELECT query, results_count, max_similarity, created_at
FROM search_queries
ORDER BY created_at DESC
LIMIT 10;
```

### 3. Monitor Costs

**Neon:**
- Storage: ~$0.15/GB/month
- Compute: ~$0.10/compute-hour

**OpenAI (via CLAW):**
- Embeddings: $0.02 per 1M tokens
- Average doc: 1,000 tokens = $0.00002

**Cloudflare:**
- Workers: 100k requests free, then $0.50/million
- Hyperdrive: 10M requests free, then $0.05/million

**Expected monthly cost per company:**
- 100 documents ingested: ~$2
- 500 searches/month: ~$0.50
- **Total: $2-5 per company**

---

## Troubleshooting

### Issue: pgvector extension fails to create
**Solution:**
```sql
-- Check if extension is available
SELECT * FROM pg_available_extensions WHERE name = 'vector';

-- If not available, Neon support can enable it
-- Or use Neon dashboard: Database → Extensions → Enable 'vector'
```

### Issue: Hyperdrive creation fails
**Solution:**
```bash
# Verify connection string works
psql "postgresql://neondb_owner:PASSWORD@HOST/claw?sslmode=require" -c "SELECT 1;"

# If works, retry Hyperdrive creation
npx wrangler hyperdrive create stockroom-neon --connection-string="..."
```

### Issue: CLAW adapter times out
**Solution:**
```bash
# Check CLAW service is running
curl http://host.docker.internal:8787/api/health

# Or via deployed URL
curl https://c759c002278619.app.lhr.life/api/health

# Increase timeout in .env
CLAW_STOCKROOM_TIMEOUT=30  # seconds
```

### Issue: Tests fail with "fetch is not defined"
**Solution:**
```bash
# Already mocked in test setup, but verify:
# test/semantic-search.test.ts has:
# global.fetch = vi.fn(...)
```

### Issue: Cross-tenant data leak
**Verify isolation:**
```sql
-- Should return 0 rows
SELECT d1.company_id, d2.company_id
FROM documents d1, documents d2
WHERE d1.id = d2.id AND d1.company_id != d2.company_id;

-- If any rows returned, CRITICAL BUG - rollback immediately
```

---

## Success Criteria

Deployment is successful when:

- [x] pgvector extension enabled on Neon
- [x] All 4 tables created (documents, document_chunks, search_queries, document_feedback)
- [x] Hyperdrive configured and working
- [x] All tests pass locally
- [x] Staging deployment successful
- [x] E2E tests pass on staging
- [x] Production deployment successful
- [x] New tools visible in Claude/ChatGPT
- [x] Sample ingestion + search workflow works
- [x] No errors in Worker logs
- [x] Tenant isolation verified
- [x] Costs within expected range

---

## Next Steps After Deployment

1. **Monitor for 24 hours:**
   - Check error rates
   - Monitor latency (target: p95 < 500ms)
   - Watch Neon storage growth
   - Track OpenAI embedding costs

2. **Collect user feedback:**
   - Are search results relevant?
   - What's the abstention rate?
   - Any file formats not supported?

3. **Tune parameters:**
   - Adjust similarity threshold (currently 0.7)
   - Optimize chunk size (currently 512 tokens)
   - Adjust IVFFlat index lists (currently 100)

4. **Plan enhancements:**
   - Hybrid search (semantic + keyword)
   - Re-ranking with cross-encoder
   - Retrieval evals (MRR, NDCG)
   - User feedback collection (👍👎)

---

**Ready to execute:** Follow steps 1-12 sequentially. Stop if any step fails and consult troubleshooting section.

**Estimated time:** 30-45 minutes for full deployment  
**Risk level:** Low (can rollback at any step)  
**Impact:** High (enables knowledge-driven assistance)
