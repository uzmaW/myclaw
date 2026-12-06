# CLAW Multi-Tenant SaaS Conversion Plan

**Goal:** Convert CLAW from local-first agent to cloud-hosted multi-tenant SaaS  
**Current Status:** CLAW has tenant isolation in DB, needs authentication & billing  
**Target:** Production-ready SaaS with user auth, tenant management, and billing

---

## Current State Assessment ✅

### Already Implemented
- ✅ **Database tenant isolation** (Row-Level Security in PostgreSQL)
  - All tables have `tenant_id` column
  - RLS policies enforce isolation
  - `claw_app` role with NOBYPASSRLS
  - Connection sets `app.tenant_id` parameter

- ✅ **Tenant-scoped operations**
  - `tenant_scope(tenant_id)` context manager
  - `tenant_workspace()` for isolated file storage
  - All tools respect tenant isolation

- ✅ **MCP server integration**
  - Already extracts tenant from identity
  - Works with Stockroom auth

### Missing Components ❌
- ❌ **User authentication** (web UI has no auth)
- ❌ **User → Tenant mapping** (no users table)
- ❌ **Tenant management** (create/update/delete tenants)
- ❌ **Billing integration** (no Stripe/payment handling)
- ❌ **Admin dashboard** (tenant analytics, usage)
- ❌ **Multi-tier pricing** (Free/Pro/Enterprise)
- ❌ **Resource quotas** (per-tenant limits)

---

## Architecture Design

### Option 1: Standalone SaaS (Recommended)
Deploy CLAW as independent service with its own auth

```
┌─ CLAW SaaS ──────────────────────────────────────────────┐
│                                                           │
│  Web UI (FastAPI)                                         │
│    ├── Auth: JWT tokens, session cookies                 │
│    ├── User signup/login                                 │
│    └── Tenant admin panel                                │
│                                                           │
│  CLAW Agent (Python)                                      │
│    ├── Multi-tenant agent loop                           │
│    ├── Tool execution (tenant-scoped)                    │
│    └── LLM inference (shared or per-tenant)              │
│                                                           │
│  Database (Neon PostgreSQL)                               │
│    ├── Users table (email, password_hash, tenant_id)     │
│    ├── Tenants table (name, plan, limits, stripe_id)     │
│    └── Existing tables (sessions, memories, etc.)        │
│                                                           │
│  Storage                                                  │
│    ├── S3/R2 for tenant workspaces                       │
│    └── data/{tenant_id}/ for local dev                   │
│                                                           │
│  LLM Inference                                            │
│    Option A: Shared llama.cpp (all tenants)              │
│    Option B: OpenAI/Anthropic API (tenant API keys)      │
│    Option C: Cloudflare Workers AI (serverless)          │
│                                                           │
└───────────────────────────────────────────────────────────┘
```

### Option 2: Integrate with Stockroom
Use Stockroom's existing auth/billing, CLAW as backend service

```
Claude/ChatGPT
      ↓
Stockroom MCP Server (Cloudflare Workers)
      ↓ MCP over HTTP
CLAW Service (FastAPI)
      ├── Receives tenant_id from Stockroom JWT
      ├── No own auth (trusts Stockroom)
      └── Bills through Stockroom meter
```

**Recommendation: Start with Option 1** (more portable, can add Option 2 later)

---

## Implementation Phases

### Phase 1: Authentication & User Management (Week 1)

#### 1.1 Database Schema
```sql
CREATE TABLE tenants (
    id TEXT PRIMARY KEY,  -- UUID or slug like 'acme-corp'
    name TEXT NOT NULL,
    plan TEXT NOT NULL DEFAULT 'free',  -- free, pro, enterprise
    status TEXT NOT NULL DEFAULT 'active',  -- active, suspended, cancelled
    stripe_customer_id TEXT,
    stripe_subscription_id TEXT,
    limits JSONB NOT NULL DEFAULT '{
        "sessions_per_month": 100,
        "memory_items": 1000,
        "document_mb": 100,
        "llm_tokens_per_month": 1000000
    }'::jsonb,
    usage JSONB NOT NULL DEFAULT '{
        "sessions": 0,
        "memory_items": 0,
        "document_mb": 0,
        "llm_tokens": 0,
        "last_reset": null
    }'::jsonb,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE users (
    id BIGSERIAL PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    name TEXT,
    role TEXT NOT NULL DEFAULT 'member',  -- owner, admin, member
    email_verified BOOLEAN NOT NULL DEFAULT false,
    last_login_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX users_tenant_idx ON users (tenant_id, id);
CREATE INDEX users_email_idx ON users (email);

CREATE TABLE api_keys (
    id TEXT PRIMARY KEY,  -- 'clawkey_...'
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    key_hash TEXT NOT NULL,  -- bcrypt hash of key
    last_used_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ,
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX api_keys_tenant_idx ON api_keys (tenant_id);
```

#### 1.2 Authentication Implementation
- Add `passlib` for password hashing
- Add `python-jose` for JWT tokens
- Add `python-multipart` for form data
- Implement `/auth/signup`, `/auth/login`, `/auth/logout`
- Add middleware to extract tenant from JWT
- Update all endpoints to require authentication

#### 1.3 Web UI Updates
- Add login/signup forms
- Add tenant switcher (for users in multiple tenants)
- Add API key management page
- Update chat UI to show tenant name

### Phase 2: Billing Integration (Week 2)

#### 2.1 Stripe Integration
```python
# claw/billing.py
import stripe

PLANS = {
    "free": {
        "name": "Free",
        "price": 0,
        "stripe_price_id": None,
        "limits": {
            "sessions_per_month": 10,
            "memory_items": 100,
            "document_mb": 10,
            "llm_tokens_per_month": 100000
        }
    },
    "pro": {
        "name": "Professional",
        "price": 29,  # USD/month
        "stripe_price_id": "price_...",
        "limits": {
            "sessions_per_month": 500,
            "memory_items": 10000,
            "document_mb": 1000,
            "llm_tokens_per_month": 10000000
        }
    },
    "enterprise": {
        "name": "Enterprise",
        "price": 299,  # USD/month
        "stripe_price_id": "price_...",
        "limits": {
            "sessions_per_month": -1,  # unlimited
            "memory_items": -1,
            "document_mb": -1,
            "llm_tokens_per_month": -1
        }
    }
}

async def create_checkout_session(tenant_id: str, plan: str):
    tenant = await get_tenant(tenant_id)
    session = stripe.checkout.Session.create(
        customer=tenant["stripe_customer_id"],
        mode="subscription",
        line_items=[{"price": PLANS[plan]["stripe_price_id"], "quantity": 1}],
        success_url=f"{BASE_URL}/billing/success",
        cancel_url=f"{BASE_URL}/billing/cancel"
    )
    return session.url

async def handle_webhook(payload: bytes, sig_header: str):
    event = stripe.Webhook.construct_event(payload, sig_header, WEBHOOK_SECRET)
    
    if event["type"] == "checkout.session.completed":
        session = event["data"]["object"]
        await update_tenant_subscription(
            customer_id=session["customer"],
            subscription_id=session["subscription"]
        )
    
    elif event["type"] == "customer.subscription.deleted":
        subscription = event["data"]["object"]
        await downgrade_tenant(subscription["customer"])
```

#### 2.2 Usage Tracking
```python
# claw/usage.py
async def track_usage(tenant_id: str, metric: str, amount: int = 1):
    """Track usage and enforce limits."""
    tenant = await get_tenant(tenant_id)
    
    # Check limit
    limit = tenant["limits"].get(metric, -1)
    if limit != -1:  # -1 means unlimited
        current = tenant["usage"].get(metric, 0)
        if current + amount > limit:
            raise QuotaExceededError(f"{metric} limit exceeded")
    
    # Increment usage
    await execute(
        """
        UPDATE tenants
        SET usage = jsonb_set(
            usage,
            $1::text[],
            to_jsonb((COALESCE((usage->>$2)::int, 0) + $3))
        ),
        updated_at = now()
        WHERE id = $4
        """,
        [metric], metric, amount, tenant_id
    )

# Usage in tools
async def run_tool(tool_name: str, ctx: ToolContext):
    # Track token usage
    if tool_name in LLM_TOOLS:
        await track_usage(ctx.tenant_id, "llm_tokens", tokens_used)
    
    # Track document storage
    if tool_name == "rag_ingest":
        await track_usage(ctx.tenant_id, "document_mb", file_size_mb)
```

#### 2.3 Billing Dashboard
- `/billing` - Current plan, usage, invoices
- `/billing/upgrade` - Plan comparison, Stripe checkout
- `/billing/portal` - Stripe customer portal link
- Usage charts (sessions, tokens, storage over time)

### Phase 3: Resource Optimization (Week 3)

#### 3.1 LLM Inference Options

**Option A: Shared llama.cpp (Current)**
- Pros: Low cost, full control
- Cons: Doesn't scale, slow on CPU
- Good for: MVP, low traffic

**Option B: OpenAI/Anthropic API**
- Pros: Fast, scalable, high quality
- Cons: Expensive ($0.03-0.60 per 1M tokens)
- Implementation:
```python
# claw/llm/providers.py
class OpenAIProvider(LLMProvider):
    async def complete(self, messages, tools, tenant_id):
        response = await openai.ChatCompletion.create(
            model="gpt-4o-mini",
            messages=messages,
            tools=tools
        )
        await track_usage(tenant_id, "llm_tokens", response.usage.total_tokens)
        return response
```

**Option C: Cloudflare Workers AI**
- Pros: Serverless, pay-per-use, fast
- Cons: Limited models, newer platform
- Implementation: Use `@cf/meta/llama-3-8b-instruct`

**Recommendation: Hybrid approach**
- Free tier: Shared llama.cpp or CF Workers AI
- Pro/Enterprise: OpenAI API (gpt-4o-mini)
- Let users bring their own API keys

#### 3.2 Storage Optimization
```python
# claw/storage.py
class TenantStorage:
    """Isolate tenant workspaces, enforce quotas."""
    
    def __init__(self, tenant_id: str, backend: str = "local"):
        self.tenant_id = tenant_id
        self.backend = backend  # local, s3, r2
        
        if backend == "local":
            self.root = Path(f"data/tenants/{tenant_id}")
        elif backend == "s3":
            self.bucket = f"claw-tenants-{tenant_id}"
    
    async def upload(self, file: UploadFile, path: str):
        # Check quota
        tenant = await get_tenant(self.tenant_id)
        current_mb = tenant["usage"]["document_mb"]
        limit_mb = tenant["limits"]["document_mb"]
        
        if limit_mb != -1 and current_mb + file_size_mb > limit_mb:
            raise QuotaExceededError("Storage limit exceeded")
        
        # Store file
        if self.backend == "local":
            dest = self.root / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("wb") as f:
                f.write(await file.read())
        elif self.backend == "s3":
            await s3_client.upload_fileobj(file.file, self.bucket, path)
        
        # Track usage
        await track_usage(self.tenant_id, "document_mb", file_size_mb)
```

#### 3.3 Database Optimization
- Add connection pooling (pgbouncer)
- Migrate to Neon serverless PostgreSQL
- Add Redis for session cache
- Archive old sessions to S3

### Phase 4: Admin Dashboard (Week 4)

#### 4.1 Admin Routes
```python
# claw/web/admin.py
@app.get("/admin/tenants")
async def list_tenants(current_user: User = Depends(require_admin)):
    """List all tenants with usage stats."""
    tenants = await query("""
        SELECT 
            t.*,
            COUNT(DISTINCT u.id) as user_count,
            COUNT(DISTINCT s.id) as session_count
        FROM tenants t
        LEFT JOIN users u ON u.tenant_id = t.id
        LEFT JOIN sessions s ON s.tenant_id = t.id
        GROUP BY t.id
        ORDER BY t.created_at DESC
    """)
    return tenants

@app.post("/admin/tenants/{tenant_id}/suspend")
async def suspend_tenant(tenant_id: str, current_user: User = Depends(require_admin)):
    """Suspend a tenant (payment failure, TOS violation)."""
    await execute(
        "UPDATE tenants SET status = 'suspended', updated_at = now() WHERE id = $1",
        tenant_id
    )
    return {"status": "suspended"}
```

#### 4.2 Analytics
- MRR (Monthly Recurring Revenue)
- Churn rate
- DAU/MAU (Daily/Monthly Active Users)
- Top tenants by usage
- System health (DB size, LLM queue length)

---

## Deployment Architecture

### Development
```bash
docker compose up -d  # Local llama.cpp + PostgreSQL
python -m claw.web    # FastAPI dev server
```

### Production (Cloud Deployment)

**Option A: Single VPS (DigitalOcean, Hetzner)**
```
┌─ VPS ($20-50/month) ────────────────────────────┐
│                                                  │
│  CLAW FastAPI (gunicorn + uvicorn workers)      │
│    ├── Reverse proxy: Nginx                     │
│    ├── SSL: Let's Encrypt                       │
│    └── Systemd service                          │
│                                                  │
│  LLM: OpenAI API (no local inference)           │
│  Database: Neon PostgreSQL (external)           │
│  Storage: S3/R2 (external)                      │
│                                                  │
└──────────────────────────────────────────────────┘

Cost: $20 VPS + $25 Neon + $5 storage + OpenAI usage
```

**Option B: Cloudflare (Serverless)**
```
┌─ Cloudflare ─────────────────────────────────────┐
│                                                   │
│  Frontend: Pages (static HTML/JS)                │
│  API: Workers (Python via Pyodide?)              │
│    └── D1 for user/tenant data                   │
│  LLM: Workers AI (@cf/meta/llama-3-8b-instruct)  │
│  Storage: R2                                      │
│  Database: Neon Hyperdrive (PostgreSQL)          │
│                                                   │
└───────────────────────────────────────────────────┘

Pros: Auto-scaling, pay-per-use, global edge
Cons: Python Workers still beta, need TypeScript port
```

**Option C: Kubernetes (Scale to 1000+ tenants)**
```
┌─ Kubernetes Cluster ──────────────────────────────┐
│                                                    │
│  Ingress: Traefik/Nginx                           │
│  API: CLAW FastAPI (10+ replicas)                 │
│  LLM: vLLM server (GPU nodes, shared inference)   │
│  Workers: Celery + Redis (async jobs)             │
│  Database: Neon/RDS PostgreSQL                    │
│  Storage: S3/R2                                    │
│                                                    │
└────────────────────────────────────────────────────┘

Cost: $500+/month, need DevOps expertise
```

**Recommendation: Start with Option A** (VPS + managed services)

---

## Migration Path

### Step 1: Add Auth to Existing CLAW (This Week)
1. Create migration: `008-users-tenants.sql`
2. Add FastAPI auth routes
3. Add login UI
4. Deploy to staging

### Step 2: Add Billing (Next Week)
1. Create Stripe account
2. Add checkout flow
3. Add usage tracking
4. Add quota enforcement

### Step 3: Deploy to Production (Week 3)
1. Set up VPS (DigitalOcean $20/month)
2. Configure Neon PostgreSQL
3. Set up Nginx + SSL
4. Deploy with systemd
5. Test with beta users

### Step 4: Scale & Optimize (Ongoing)
1. Monitor usage
2. Optimize LLM costs (switch to OpenAI API)
3. Add Redis cache
4. Migrate to K8s if needed

---

## Pricing Strategy

### Free Tier
- **Price:** $0
- **Limits:**
  - 10 sessions/month
  - 100 memory items
  - 10 MB documents
  - 100K LLM tokens/month
- **Target:** Hobbyists, students

### Professional
- **Price:** $29/month
- **Limits:**
  - 500 sessions/month
  - 10,000 memory items
  - 1 GB documents
  - 10M LLM tokens/month (~30K messages)
- **Target:** Solo developers, small teams

### Enterprise
- **Price:** $299/month (or custom)
- **Limits:** Unlimited
- **Features:**
  - Dedicated support
  - Custom model fine-tuning
  - On-prem deployment option
  - SLA guarantee
- **Target:** Large teams, enterprises

### Unit Economics
- **COGS per Pro customer:**
  - LLM: $3-10 (OpenAI API, 10M tokens)
  - Database: $5 (Neon PostgreSQL)
  - Storage: $1 (S3/R2)
  - **Total: $9-16/month**
- **Gross margin: 45-70%**

---

## Security Considerations

### Authentication
- Password: bcrypt with 12 rounds
- JWT: HS256 with 24h expiry
- Refresh tokens: 30 day expiry
- API keys: bcrypt hash, prefix `clawkey_`

### Tenant Isolation
- ✅ Database: RLS policies (already implemented)
- ✅ Filesystem: Separate directories per tenant
- ✅ LLM context: Clear between tenants
- Add: Network isolation for tools (run_shell in containers)

### Compliance
- GDPR: Add data export, deletion endpoints
- SOC 2: Log all access, encrypt at rest
- CCPA: Add opt-out, disclosure

---

## Next Steps (Immediate)

1. **Create migration** `008-users-tenants.sql` ✅
2. **Install auth dependencies:**
   ```bash
   pip install passlib[bcrypt] python-jose[cryptography] python-multipart stripe
   ```
3. **Implement auth routes** in `claw/web/auth.py`
4. **Update web UI** with login form
5. **Test locally** with 2-3 test tenants
6. **Deploy to staging**
7. **Beta test** with early users

---

## Success Metrics

**Week 1:**
- [ ] Auth implemented and tested
- [ ] 3 test tenants created
- [ ] All endpoints require authentication

**Week 2:**
- [ ] Stripe integration complete
- [ ] Usage tracking working
- [ ] Quota enforcement tested

**Week 3:**
- [ ] Production deployment live
- [ ] 10 beta users signed up
- [ ] $0 MRR (free tier)

**Month 2:**
- [ ] 100 users signed up
- [ ] 10 paid customers ($290 MRR)
- [ ] <1% error rate

**Month 6:**
- [ ] 1,000 users
- [ ] 100 paid customers ($2,900 MRR)
- [ ] Break-even on hosting costs

---

**Ready to implement? Start with Phase 1: Authentication & User Management**
