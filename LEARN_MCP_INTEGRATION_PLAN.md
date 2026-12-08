# Learn-MCP Integration Plan for CLAW

## Objective
Apply concepts and implementations from learn-mcp bootcamp steps to enhance CLAW's MCP server capabilities.

## Current State

### CLAW MCP Server (`claw/mcp_server.py`)
✅ **Already Has:**
- Tools (29 total) exposed via FastMCP
- Resources: `ui://claw/app` (MCP Apps widget)
- Skills: Served as `skill://` resources
- Authentication: Remote auth + static tokens
- Multi-tenancy: Via `normalize_tenant()`, `tenant_scope()`
- Prompts: None implemented yet
- FastMCP framework (modern Python MCP SDK)

### Learn-MCP Steps
- ✅ Step 00-02: Basic setup, tools design
- ⚠️ Step 03-07: **MISSING** (resources, auth, D1, Neon, multi-tenancy)
- ✅ Step 08: Semantic search (pgvector) - **CLAW has this!**
- ⚠️ Step 09-20: **MISSING** (MCP Apps, skills, DO, queues, workflows, etc.)
- ✅ Step 21: Stockroom integration - **CLAW has stockroom tool!**

## Integration Strategy

### Phase 1: Enhance CLAW's MCP Server (High Priority)
These features directly improve CLAW's MCP capabilities:

1. **Add MCP Prompts** (from Step 03)
   - Add `mcp.list_prompts()` handler
   - Add `mcp.get_prompt()` handler  
   - Create prompts for common workflows:
     * `analyze_csv` - Profile and analyze uploaded CSV
     * `summarize_docs` - Summarize RAG documents
     * `weekly_summary` - Summarize session activity
     * `forecast_data` - Forecast time series

2. **Enhance Resources** (from Step 03)
   - Already has: `ui://claw/app`
   - Already has: `skill://` resources
   - **Add:** `session://{id}` resources (read session transcripts)
   - **Add:** `memory://{id}` resources (read memory entries)
   - **Add:** `doc://{id}` resources (read RAG documents)
   - Add `resources/list_changed` notifications

3. **Document Current Multi-tenancy** (from Step 07)
   - CLAW already has `tenancy.py` with `normalize_tenant()` and `tenant_scope()`
   - Document how it works in NOTES.md
   - Add examples of tenant isolation

4. **Add Observability** (from Step 17)
   - CLAW already has `monitoring.py` and `usage.py`
   - Expose monitoring data via MCP resource: `metrics://current`
   - Add health check tool: `claw_health`

### Phase 2: Backfill Learn-MCP Steps (Learning/Reference)
Implement missing steps as standalone Cloudflare Workers for the bootcamp:

1. **Step 03: Resources & Prompts**
   - Notes server with note:// resources
   - `summarize_notes` prompt
   - Deploy to Cloudflare

2. **Step 04: Auth + D1**
   - Add Better Auth integration
   - Use D1 for notes storage
   - Per-user data isolation

3. **Step 05-06: Relational DB + Neon**
   - D1 relational schema
   - Neon postgres connection
   - Migration guide

4. **Step 07: Multi-tenancy**
   - Tenant isolation patterns
   - Tenant-scoped KV namespaces
   - Document lessons learned from CLAW's implementation

5. **Step 09-10: MCP Apps + Skills**
   - Generative UI widgets
   - Skills served over MCP
   - Reference CLAW's existing skills

6. **Step 11-15: Advanced Cloudflare**
   - Durable Objects for state
   - Queues for async work
   - Workflows for orchestration
   - Tasks and Events

7. **Step 16-18: Production Hardening**
   - Security best practices
   - Testing & observability
   - Deploy & validate

8. **Step 19-20: Dashboard + Billing**
   - Generative UI dashboard
   - Usage tracking
   - Billing integration

## Implementation Order

### Immediate (Today)
1. ✅ MCP Desktop App - **DONE** (blocked on GTK deps)
2. ⏭️ Add MCP Prompts to CLAW
3. ⏭️ Add session/memory/doc resources to CLAW
4. ⏭️ Fix CLAW dependencies (`python-jose`)

### Short Term (This Week)
5. ⏭️ Implement step-03 (resources & prompts) for learn-mcp
6. ⏭️ Implement step-04 (auth + D1) for learn-mcp
7. ⏭️ Implement step-05-07 (databases & multi-tenancy) for learn-mcp

### Medium Term (Next Week)
8. ⏭️ Implement step-09-15 (MCP Apps, Skills, CF primitives)
9. ⏭️ Implement step-16-20 (Production, Dashboard, Billing)
10. ⏭️ Update all documentation

## Success Criteria

### For CLAW
- [ ] Prompts working in claude.ai and ChatGPT
- [ ] Sessions accessible as resources
- [ ] Memories accessible as resources
- [ ] Documents accessible as resources
- [ ] list_changed notifications sent
- [ ] CLAW docker container starts successfully
- [ ] All 29 tools still work

### For learn-mcp
- [ ] Steps 03-07 deployed and tested
- [ ] Steps 09-20 deployed and tested
- [ ] All screenshots captured
- [ ] All NOTES.md files complete
- [ ] All steps tagged and pushed
- [ ] Submission form completed

## Files to Modify

### CLAW
- `claw/mcp_server.py` - Add prompts, resources
- `claw/requirements.txt` - Add `python-jose[cryptography]`
- `claw/mcp_ui/index.html` - Update if needed
- `docs/mcp-integration.md` - New documentation

### learn-mcp
- `step-03-resources-and-prompts/` - Full implementation
- `step-04-auth/` through `step-20-billing/` - Full implementations
- Each step's `NOTES.md` - Reflections and learnings

## Next Steps

**Run this command to start:**
```bash
# 1. Fix CLAW dependencies first
cd /mnt/workingdir/piaic_projects/claw
echo "python-jose[cryptography]" >> requirements.txt
docker compose build claw
docker compose up -d claw

# 2. Add prompts to CLAW
# (modify mcp_server.py)

# 3. Implement step-03
cd /mnt/workingdir/piaic_projects/learn-mcp/step-03-resources-and-prompts
# (copy from step-02, add resources & prompts)
npm run dev
```

## References
- [CLAW MCP Server](/mnt/workingdir/piaic_projects/claw/claw/mcp_server.py)
- [Learn-MCP Bootcamp](/mnt/workingdir/piaic_projects/learn-mcp/README.md)
- [MCP Specification](https://modelcontextprotocol.io/specification/2026-07-28/)
- [FastMCP Documentation](https://github.com/jlowin/fastmcp)
