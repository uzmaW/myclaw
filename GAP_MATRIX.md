# CLAW Project: Detailed Gap Matrix
## Tutorial Steps vs Implementation Status

**Reference:** learn-mcp tutorial (Stockroom MCP App)  
**Date:** December 6, 2026

---

## Color Legend

- 🟢 **Complete** - Fully implemented and tested
- 🟡 **Partial** - Implemented but needs work
- 🔴 **Missing** - Not implemented
- ⚪ **N/A** - Not applicable (justified)

---

## Tutorial Steps Completion Matrix

| Step | Topic | learn-mcp | Stockroom | CLAW Python | Priority |
|------|-------|-----------|-----------|-------------|----------|
| 00 | Readiness Check | 🟢 | 🟢 | 🟢 | ✅ Done |
| 01 | Hello World | 🟢 | 🟢 | 🟢 | ✅ Done |
| 02 | Tool Design | 🟢 | 🟢 | 🟢 | ✅ Done |
| 03 | Resources & Prompts | 🟡 | 🟢 | 🟢 | ✅ Done |
| 04 | Auth | ⚪ | 🟢 | 🔴 | 🔴 Critical |
| 05 | Relational DBs | ⚪ | 🟢 | 🟢* | ✅ Done |
| 06 | Neon Production | ⚪ | ⚪ | 🟢* | ⚪ N/A |
| 07 | Multi-tenancy | ⚪ | 🟢 | 🔴 | 🔴 Critical |
| 08 | Semantic Search | ⚪ | 🔴 | 🟢 | 🔴 Critical |
| 09 | MCP Apps UI | ⚪ | 🟢 | 🔴 | 🟡 High |
| 10 | Skills over MCP | ⚪ | 🟢 | 🟢 | ✅ Done |
| 11 | Durable Objects | ⚪ | 🟢 | ⚪ | ✅ Done |
| 12 | Queues | ⚪ | 🟢 | ⚪ | ✅ Done |
| 13 | Workflows | ⚪ | 🟢 | ⚪ | ✅ Done |
| 14 | Tasks | ⚪ | 🟢 | ⚪ | ✅ Done |
| 15 | Events | ⚪ | 🟢 | ⚪ | ✅ Done |
| 16 | Security | ⚪ | 🟢 | 🟡 | 🟡 High |
| 17 | Testing | ⚪ | 🟢 | 🟡 | 🟡 High |
| 18 | Deploy | ⚪ | 🟢 | 🟡 | ✅ Done |
| 19 | UI Dashboard | ⚪ | 🟢 | 🔴 | 🟡 High |
| 20 | Billing | ⚪ | 🟢 | 🔴 | 🔴 Critical |
| 21 | Capstone | ⚪ | 🟡 | ⚪ | 🟡 High |

*CLAW uses local Postgres instead of Neon

---

## Feature Comparison Matrix

### Core MCP Features

| Feature | Tutorial Expects | Stockroom | CLAW Python | Gap Analysis |
|---------|------------------|-----------|-------------|--------------|
| **Stateless Handler** | ✅ Required | 🟢 `createMcpHandler` | 🔴 FastMCP (stateful) | CLAW not cloud-native |
| **Tool Annotations** | ✅ Required | 🟢 readOnly/destructive/openWorld | 🟢 Partial | Both OK |
| **Zod Schemas** | ✅ Required | 🟢 All tools | 🟡 Pydantic only | Different validation |
| **Structured Output** | ✅ Required | 🟢 All tools | 🟢 All tools | Both OK |
| **Resources** | ✅ Required | 🟢 Skills URIs | 🟢 Skills URIs | Both OK |
| **Prompts** | ✅ Required | 🟡 Via skills | 🟡 Via skills | Could be better |

### Authentication & Authorization

| Feature | Tutorial Expects | Stockroom | CLAW Python | Gap Analysis |
|---------|------------------|-----------|-------------|--------------|
| **OAuth 2.0** | ✅ Required | 🟢 Better Auth | 🔴 None | CLAW blocks enterprise |
| **Device Flow** | ✅ Required | 🟢 Implemented | 🔴 None | CLAW manual tokens |
| **Companies/Orgs** | ✅ Required | 🟢 Organization plugin | 🔴 None | CLAW single-user |
| **Roles (Owner/Admin/Member)** | ✅ Required | 🟢 Full RBAC | 🔴 None | CLAW no roles |
| **SSO** | ✅ Required | 🟢 `@better-auth/sso` | 🔴 None | CLAW no SSO |
| **Token Validation** | ✅ Required | 🟢 `/identity` endpoint | 🟡 Static tokens | CLAW insecure |
| **Audience Check** | ✅ Required | 🟢 Enforced | 🔴 None | CLAW no check |

### Multi-Tenancy

| Feature | Tutorial Expects | Stockroom | CLAW Python | Gap Analysis |
|---------|------------------|-----------|-------------|--------------|
| **Company ID Filtering** | ✅ Required | 🟢 All queries | 🔴 None | CLAW no isolation |
| **Row-Level Security** | ✅ Required | 🟡 Manual WHERE | 🔴 None | Both lack native RLS |
| **Tenant-Scoped Keys** | ✅ Required | 🟢 DOs keyed by company | 🔴 None | CLAW global keys |
| **Cross-Tenant Tests** | ✅ Required | 🟢 Extensive | 🔴 None | CLAW untested |
| **Member Management** | ✅ Required | 🟢 Full CRUD | 🔴 None | CLAW no members |

### Data & Storage

| Feature | Tutorial Expects | Stockroom | CLAW Python | Gap Analysis |
|---------|------------------|-----------|-------------|--------------|
| **Relational DB** | Neon Postgres | 🟢 D1 (SQLite) | 🟢 Postgres 16 | Different DB |
| **Migrations** | ✅ Required | 🟢 D1 migrations | 🟡 SQL scripts | CLAW ad-hoc |
| **Connection Pooling** | Neon | ⚪ N/A (D1) | 🟡 None | CLAW direct connect |
| **pgvector** | ✅ Required | 🔴 None | 🟢 Full | Stockroom critical gap |
| **Semantic Search** | ✅ Required | 🔴 None | 🟢 RAG + search | Stockroom critical gap |
| **Embeddings** | ✅ Required | 🔴 None | 🟢 llama.cpp | Stockroom needs Vectorize |
| **KV Store** | ✅ Required | 🟢 Workers KV | ⚪ N/A | Different use case |

### Cloudflare Primitives

| Feature | Tutorial Expects | Stockroom | CLAW Python | Gap Analysis |
|---------|------------------|-----------|-------------|--------------|
| **Durable Objects** | ✅ Required | 🟢 2 classes | ⚪ N/A | CLAW local state |
| **Queues** | ✅ Required | 🟢 2 queues | ⚪ N/A | CLAW no async jobs |
| **Workflows** | ✅ Required | 🟢 Reports workflow | ⚪ N/A | CLAW no orchestration |
| **Workers AI** | 🟡 Optional | 🔴 None | 🟢 llama.cpp | Different approach |
| **Vectorize** | 🟡 Optional | 🔴 None | ⚪ N/A | Stockroom should add |
| **R2** | 🟡 Optional | 🔴 None | ⚪ N/A | Could add file storage |

### MCP Extensions

| Feature | Tutorial Expects | Stockroom | CLAW Python | Gap Analysis |
|---------|------------------|-----------|-------------|--------------|
| **MCP Apps** | ✅ Required | 🟢 3 widgets | 🔴 None | CLAW terminal only |
| **Tasks** | ✅ Required | 🟢 Report tasks | ⚪ N/A | CLAW synchronous |
| **Events** | ✅ Required | 🟢 2 descriptors | 🔴 None | CLAW no push |
| **Skills (beta)** | ✅ Required | 🟢 Shared + tenant | 🟢 Markdown skills | Different approach |
| **Elicitation** | 🟡 Optional | 🟡 Via UI only | 🟢 Built-in | CLAW better |

### Business Features

| Feature | Tutorial Expects | Stockroom | CLAW Python | Gap Analysis |
|---------|------------------|-----------|-------------|--------------|
| **Metered Billing** | ✅ Required | 🟢 CompanyMeter DO | 🔴 None | CLAW free only |
| **Plan Tiers** | ✅ Required | 🟢 Free/Starter/Pro | 🔴 None | CLAW no tiers |
| **Stripe Integration** | ✅ Required | 🟢 Checkout + webhooks | 🔴 None | CLAW cannot charge |
| **Quota Enforcement** | ✅ Required | 🟢 402 when exceeded | 🔴 None | CLAW unlimited |
| **Usage Dashboard** | ✅ Required | 🟡 Via audit logs | 🔴 None | Both could improve |

### Security & Ops

| Feature | Tutorial Expects | Stockroom | CLAW Python | Gap Analysis |
|---------|------------------|-----------|-------------|--------------|
| **Rate Limiting** | ✅ Required | 🟢 Per user/tool | 🔴 None | CLAW DoS risk |
| **Audit Logs** | ✅ Required | 🟢 All tool calls | 🔴 None | CLAW no audit |
| **Threat Model** | ✅ Required | 🟢 Documented | 🔴 None | CLAW no doc |
| **Input Validation** | ✅ Required | 🟢 Zod all tools | 🟢 Pydantic | Both OK |
| **Error Handling** | ✅ Required | 🟢 Structured logs | 🟡 Basic | CLAW ad-hoc |
| **Observability** | ✅ Required | 🟢 Trace IDs, logs | 🟡 Basic | CLAW prints only |

### Testing & Quality

| Feature | Tutorial Expects | Stockroom | CLAW Python | Gap Analysis |
|---------|------------------|-----------|-------------|--------------|
| **Unit Tests** | ✅ Required | 🟢 10 test files | 🟡 4 test files | CLAW less coverage |
| **Integration Tests** | ✅ Required | 🟢 E2E script | 🟡 Basic | CLAW ad-hoc |
| **Evals** | ✅ Required | 🟡 Basic evals | 🔴 None | Both need more |
| **Type Safety** | ✅ Required | 🟢 TypeScript strict | 🟡 Python hints | TypeScript better |
| **CI/CD** | ✅ Required | 🟢 GitHub Actions | 🟡 None | CLAW manual deploy |

### Developer Experience

| Feature | Tutorial Expects | Stockroom | CLAW Python | Gap Analysis |
|---------|------------------|-----------|-------------|--------------|
| **Local Dev** | ✅ Required | 🟢 `wrangler dev` | 🟢 Docker Compose | Both OK |
| **Hot Reload** | ✅ Required | 🟢 Wrangler | 🟡 Manual restart | CLAW slower |
| **Staging Env** | ✅ Required | 🟢 Configured | 🔴 None | CLAW prod-only |
| **Docs** | ✅ Required | 🟡 README only | 🟢 Full docs/ | CLAW better |
| **NOTES.md** | ✅ Required | 🟡 Steps 0-2 only | ⚪ N/A | Need Step 21 |

---

## Critical Path Items

### Must Fix for Production (Stockroom)

1. **Semantic Search** 🔴
   - Current: D1 LIKE queries only
   - Need: Vectorize + embeddings
   - Impact: Blocks knowledge retrieval
   - Effort: 2-3 weeks

2. **Eval Framework** 🟡
   - Current: Basic evals in test/evals.test.ts
   - Need: RAG accuracy, tool selection, multi-turn
   - Impact: Confidence in behavior
   - Effort: 2-3 weeks

3. **Step 21 Documentation** 🟡
   - Current: No explicit capstone NOTES.md
   - Need: Reflection + portfolio piece
   - Impact: Hackathon requirement
   - Effort: 1 week

### Must Fix for Production (CLAW Python)

1. **Multi-Tenancy** 🔴
   - Current: Single-user only
   - Need: Organizations, row-level security
   - Impact: Blocks SaaS deployment
   - Effort: 4-6 weeks

2. **OAuth Integration** 🔴
   - Current: Static tokens
   - Need: Better Auth or similar
   - Impact: Blocks enterprise adoption
   - Effort: 2-3 weeks

3. **Billing** 🔴
   - Current: Free for all
   - Need: Stripe + metering
   - Impact: Cannot monetize
   - Effort: 3-4 weeks

---

## Risk Matrix

### High Risk (Red)

| Risk | Stockroom | CLAW | Mitigation |
|------|-----------|------|------------|
| Cross-tenant data leak | 🟡 Low (tested) | 🔴 High (no isolation) | Stockroom: more tests. CLAW: build multi-tenancy |
| Token theft | 🟡 Medium (OAuth) | 🔴 High (static) | Stockroom: rotate keys. CLAW: add OAuth |
| Quota bypass | 🟡 Low (metered) | 🔴 High (unlimited) | Stockroom: audit. CLAW: add metering |
| Knowledge retrieval fails | 🔴 High (no pgvector) | 🟡 Low (has RAG) | Stockroom: add Vectorize |
| DoS attack | 🟡 Low (rate limited) | 🔴 High (no limits) | CLAW: add rate limiting |

### Medium Risk (Yellow)

| Risk | Stockroom | CLAW | Mitigation |
|------|-----------|------|------------|
| Model hallucination | 🟡 Medium (no evals) | 🟡 Medium (no evals) | Both: add eval framework |
| Deployment failure | 🟡 Low (CI/CD) | 🟡 Medium (manual) | CLAW: add CI/CD |
| Poor UX | 🟡 Medium (basic UI) | 🟡 Medium (terminal) | Stockroom: improve widgets. CLAW: add web UI |

---

## Investment Priorities

### Option A: Complete Stockroom (Tutorial Focus)
**Timeline:** 3-4 weeks  
**Cost:** ~$15k (1 FTE)  
**Gets:**
- ✅ Semantic search (Vectorize)
- ✅ Eval framework
- ✅ Step 21 capstone
- ✅ Production-ready multi-tenant MCP server

### Option B: Fix CLAW (Python-First)
**Timeline:** 3-4 months  
**Cost:** ~$45k (1 FTE)  
**Gets:**
- ✅ Multi-tenancy
- ✅ OAuth/SSO
- ✅ Billing/metering
- ✅ Cloud deployment
- ⚠️ Still no MCP Apps UI

### Option C: Hybrid Architecture (Best of Both)
**Timeline:** 6-8 weeks  
**Cost:** ~$30k (2 FTE)  
**Gets:**
- ✅ Stockroom multi-tenant infrastructure
- ✅ CLAW rich toolset (29 tools)
- ✅ Semantic search (Vectorize)
- ✅ MCP Apps UI
- ✅ Flexible deployment (cloud + local)

**Recommended:** **Option C** - best ROI, fastest to market

---

## Hackathon Readiness Checklist

### Stockroom Submission

- [x] Working MCP server deployed
- [x] Multi-tenant with proper isolation
- [x] OAuth/SSO ready
- [x] MCP Apps UI with widgets
- [x] Billing/metering
- [x] CI/CD pipeline
- [ ] Semantic search (3 weeks)
- [ ] Step 21 NOTES.md (1 week)
- [x] Production URL: `https://stockroom-sales.meenathemes.workers.dev/mcp`

**Status:** 8/10 complete, **submittable today** (with caveats)

### CLAW Python Submission

- [x] Working MCP server (local)
- [x] 29 tools (rich ecosystem)
- [x] Semantic search (pgvector)
- [x] Skills layer
- [x] Sub-agents
- [ ] Multi-tenancy
- [ ] OAuth/SSO
- [ ] Billing
- [ ] MCP Apps UI
- [ ] Production deployment

**Status:** 5/10 complete, **not submittable** (single-user only)

---

## Comparison Summary

| Criteria | Stockroom | CLAW Python | Hybrid |
|----------|-----------|-------------|--------|
| **Tutorial Completion** | 19/22 (86%) | N/A | 22/22 (100%) |
| **Multi-Tenant Ready** | ✅ Yes | ❌ No | ✅ Yes |
| **Enterprise Auth** | ✅ Yes | ❌ No | ✅ Yes |
| **Semantic Search** | ❌ No | ✅ Yes | ✅ Yes |
| **MCP Apps UI** | ✅ Yes | ❌ No | ✅ Yes |
| **Billing** | ✅ Yes | ❌ No | ✅ Yes |
| **Rich Toolset** | ⚠️ 15 tools | ✅ 29 tools | ✅ 29+ tools |
| **Cloud Deployment** | ✅ Yes | ❌ No | ✅ Yes |
| **Local Option** | ❌ No | ✅ Yes | ✅ Yes |
| **Production Ready** | 🟡 Yes* | ❌ No | ✅ Yes |

*Stockroom production-ready except semantic search

---

## Final Recommendation

**For Hackathon:** Submit **Stockroom** - it's 86% complete and production-ready

**For Product:** Build **Hybrid** architecture in next 6-8 weeks

**For CLAW:** Add multi-tenancy as separate 3-4 month project

---

**Last Updated:** December 6, 2026  
**Next Review:** After Step 8 completion (semantic search)
