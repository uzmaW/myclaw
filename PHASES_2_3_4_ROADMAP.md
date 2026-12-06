# CLAW Multi-Tenant SaaS - Phases 2-4 Roadmap

**Current Status:** Phase 1 (Authentication) COMPLETE ✅  
**Date:** December 6, 2026 16:01 UTC+5  
**Overall Progress:** 25% (1/4 phases done)

---

## 🎯 Completed: Phase 1 (Authentication)

✅ Database schema (7 tables)  
✅ Auth module (JWT, bcrypt, roles)  
✅ Auth routes (8 endpoints)  
✅ Login/signup UI  
✅ Test tenants created  
✅ Middleware protection  
✅ Tenant isolation working  

**Result:** Full authentication system ready for production

---

## 📋 Phase 2: Billing & Subscriptions (Week 2)

### Goals
- Integrate Stripe for payments
- Track usage per tenant
- Enforce quota limits
- Handle subscription lifecycle

### Tasks

#### 1. Stripe Setup (Day 1 - 2 hours)
```bash
# Install Stripe SDK
pip install stripe

# Get API keys from Stripe Dashboard
# - Test keys for development
# - Production keys for live deployment
```

**Files to create:**
- `claw/billing.py` - Stripe integration logic
- `claw/usage.py` - Usage tracking and quota enforcement
- `claw/web/billing_routes.py` - HTTP endpoints

#### 2. Billing Routes (Day 1-2 - 4 hours)

**Endpoints to implement:**
```python
# claw/web/billing_routes.py

@router.post("/billing/checkout")
async def create_checkout_session(plan: str, user: User):
    """Create Stripe checkout session for plan upgrade."""
    # Create Stripe customer if not exists
    # Create checkout session for plan
    # Return checkout URL
    
@router.get("/billing/portal")
async def customer_portal(user: User):
    """Generate Stripe customer portal link."""
    # Get tenant's stripe_customer_id
    # Create portal session
    # Return portal URL

@router.post("/billing/webhook")
async def stripe_webhook(request: Request):
    """Handle Stripe webhook events."""
    # Verify webhook signature
    # Handle events:
    #   - checkout.session.completed
    #   - customer.subscription.created
    #   - customer.subscription.updated
    #   - customer.subscription.deleted
    #   - invoice.payment_succeeded
    #   - invoice.payment_failed

@router.get("/billing/usage")
async def get_usage(user: User):
    """Get current usage stats for tenant."""
    # Return: sessions, tokens, storage, limits
```

#### 3. Usage Tracking (Day 2-3 - 4 hours)

**Implementation:**
```python
# claw/usage.py

async def track_usage(tenant_id: str, metric: str, amount: int = 1):
    """Track usage and enforce limits."""
    tenant = await get_tenant(tenant_id)
    
    # Check limit
    limit = tenant["limits"].get(metric, -1)
    if limit != -1:  # -1 = unlimited
        current = tenant["usage"].get(metric, 0)
        if current + amount > limit:
            raise QuotaExceededError(f"{metric} limit exceeded")
    
    # Increment usage
    await increment_tenant_usage(tenant_id, metric, amount)

async def reset_monthly_usage():
    """Reset usage counters (run on 1st of month)."""
    await execute("""
        UPDATE tenants 
        SET usage = jsonb_build_object(
            'sessions', 0,
            'memory_items', 0,
            'document_mb', 0,
            'llm_tokens', 0,
            'last_reset', CURRENT_TIMESTAMP
        )
        WHERE (usage->>'last_reset')::timestamptz < date_trunc('month', CURRENT_TIMESTAMP)
    """)
```

**Where to add tracking:**
```python
# In claw/core/agent.py
async def run_agent_turn(...):
    # ... existing code ...
    await track_usage(ctx.tenant_id, "llm_tokens", tokens_used)
    await track_usage(ctx.tenant_id, "sessions", 1)

# In claw/tools/rag.py
async def rag_ingest(...):
    # ... existing code ...
    file_size_mb = file_size / (1024 * 1024)
    await track_usage(ctx.tenant_id, "document_mb", file_size_mb)

# In claw/core/memory.py
async def remember(...):
    # ... existing code ...
    await track_usage(ctx.tenant_id, "memory_items", 1)
```

#### 4. Billing UI (Day 3-4 - 3 hours)

**Create:** `claw/web/static/billing.html`

**Features:**
- Current plan display
- Usage meters (sessions, tokens, storage)
- Progress bars with percentages
- Upgrade button → Stripe Checkout
- Manage subscription button → Stripe Portal
- Invoice history
- Cancel subscription option

#### 5. Webhook Handling (Day 4 - 2 hours)

**Stripe webhook events:**
```python
# claw/billing.py

async def handle_checkout_completed(session):
    """User completed checkout - activate subscription."""
    tenant_id = session.metadata.get("tenant_id")
    subscription_id = session.subscription
    customer_id = session.customer
    
    # Update tenant
    await execute("""
        UPDATE tenants
        SET stripe_customer_id = $1,
            stripe_subscription_id = $2,
            stripe_subscription_status = 'active',
            plan = $3,
            status = 'active',
            updated_at = now()
        WHERE id = $4
    """, customer_id, subscription_id, plan, tenant_id)
    
    # Update limits based on plan
    await update_tenant_limits(tenant_id, plan)
    
    # Log billing event
    await log_billing_event(tenant_id, "subscription.created", session)

async def handle_subscription_deleted(subscription):
    """Subscription cancelled - downgrade to free."""
    customer_id = subscription.customer
    
    # Find tenant
    tenant = await query_one(
        "SELECT id FROM tenants WHERE stripe_customer_id = $1",
        customer_id
    )
    
    # Downgrade to free plan
    await execute("""
        UPDATE tenants
        SET plan = 'free',
            stripe_subscription_status = 'cancelled',
            updated_at = now()
        WHERE id = $1
    """, tenant["id"])
    
    # Update limits to free tier
    await update_tenant_limits(tenant["id"], "free")
```

#### 6. Testing (Day 5 - 2 hours)

**Test checklist:**
- [ ] Create checkout session
- [ ] Complete test payment
- [ ] Verify subscription activated
- [ ] Test usage tracking
- [ ] Hit quota limit
- [ ] Verify blocked when exceeded
- [ ] Upgrade plan
- [ ] Verify new limits
- [ ] Cancel subscription
- [ ] Verify downgrade to free

**Stripe test cards:**
- Success: `4242 4242 4242 4242`
- Decline: `4000 0000 0000 0002`

### Deliverables

**Files to create:**
1. `claw/billing.py` (~300 lines)
2. `claw/usage.py` (~200 lines)
3. `claw/web/billing_routes.py` (~250 lines)
4. `claw/web/static/billing.html` (~200 lines)
5. Update existing files with `track_usage()` calls

**Est. Time:** 2-3 days (16-24 hours)

---

## 📋 Phase 3: Optimization & Production (Week 3)

### Goals
- Optimize LLM costs
- Add caching
- Improve performance
- Deploy to production

### Tasks

#### 1. LLM Provider Strategy (Day 1 - 3 hours)

**Options:**

**A. Hybrid Model (Recommended)**
```python
# Free tier: Local llama.cpp
# Pro tier: OpenAI gpt-4o-mini
# Enterprise: OpenAI gpt-4o or custom

# claw/llm/providers.py
class LLMProvider:
    @staticmethod
    def for_tenant(tenant):
        if tenant["plan"] == "free":
            return LocalLLM()
        elif tenant["plan"] == "pro":
            return OpenAIProvider(model="gpt-4o-mini")
        else:
            return OpenAIProvider(model="gpt-4o")
```

**B. Bring Your Own Key**
```python
# Allow users to provide their own API keys
# Stored in tenants.settings JSONB column
if tenant["settings"].get("openai_api_key"):
    return OpenAIProvider(api_key=tenant["settings"]["openai_api_key"])
```

#### 2. Storage Optimization (Day 1 - 2 hours)

**Implement S3/R2 storage:**
```python
# claw/storage.py

class TenantStorage:
    def __init__(self, tenant_id: str):
        self.tenant_id = tenant_id
        self.backend = settings.storage_backend  # 'local' or 's3'
        
    async def upload(self, file: UploadFile, path: str):
        # Check quota
        tenant = await get_tenant(self.tenant_id)
        current_mb = tenant["usage"]["document_mb"]
        limit_mb = tenant["limits"]["document_mb"]
        
        if limit_mb != -1 and current_mb + file_size_mb > limit_mb:
            raise QuotaExceededError("Storage limit exceeded")
        
        # Store file
        if self.backend == "s3":
            await s3_client.upload_fileobj(file.file, bucket, key)
        else:
            # Store locally in data/tenants/{tenant_id}/
            dest = Path(f"data/tenants/{self.tenant_id}/{path}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("wb") as f:
                f.write(await file.read())
        
        # Track usage
        await track_usage(self.tenant_id, "document_mb", file_size_mb)
```

#### 3. Redis Caching (Day 2 - 3 hours)

```python
# claw/cache.py

import redis.asyncio as redis

cache = redis.from_url(settings.redis_url)

async def get_cached_embeddings(text: str):
    """Cache embeddings to avoid recomputation."""
    key = f"embedding:{hash(text)}"
    cached = await cache.get(key)
    if cached:
        return json.loads(cached)
    
    # Generate embedding
    embedding = await generate_embedding(text)
    
    # Cache for 7 days
    await cache.setex(key, 7 * 24 * 3600, json.dumps(embedding))
    return embedding

async def get_cached_user(user_id: int):
    """Cache user data to reduce DB queries."""
    key = f"user:{user_id}"
    cached = await cache.get(key)
    if cached:
        return json.loads(cached)
    
    user = await query_one("SELECT * FROM users WHERE id = $1", user_id)
    await cache.setex(key, 300, json.dumps(user))  # 5 min cache
    return user
```

#### 4. Database Optimization (Day 2 - 2 hours)

**Add indexes:**
```sql
-- Optimize common queries
CREATE INDEX IF NOT EXISTS sessions_tenant_updated 
ON sessions (tenant_id, updated_at DESC);

CREATE INDEX IF NOT EXISTS messages_session_created
ON messages (session_id, created_at);

CREATE INDEX IF NOT EXISTS tool_events_tenant_created
ON tool_events (tenant_id, created_at DESC);
```

**Connection pooling:**
```python
# Already using Neon with Hyperdrive (Stockroom)
# For CLAW, add pgbouncer or use asyncpg pool

from asyncpg import create_pool

pool = await create_pool(
    settings.db_url,
    min_size=5,
    max_size=20,
)
```

#### 5. Monitoring (Day 3 - 3 hours)

```python
# claw/monitoring.py

from prometheus_client import Counter, Histogram, Gauge

# Metrics
requests_total = Counter('claw_requests_total', 'Total requests', ['method', 'endpoint'])
request_duration = Histogram('claw_request_duration_seconds', 'Request duration')
active_sessions = Gauge('claw_active_sessions', 'Active sessions', ['tenant'])
llm_tokens_total = Counter('claw_llm_tokens_total', 'LLM tokens used', ['tenant', 'model'])

@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    with request_duration.time():
        response = await call_next(request)
        requests_total.labels(request.method, request.url.path).inc()
        return response
```

#### 6. Production Deployment (Day 4-5 - 4 hours)

**VPS Setup (DigitalOcean $20/month):**
```bash
# 1. Create droplet (Ubuntu 22.04)
# 2. Install dependencies
apt update && apt upgrade -y
apt install python3.11 python3.11-venv nginx certbot -y

# 3. Clone repo
git clone <repo> /opt/claw
cd /opt/claw

# 4. Install dependencies
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 5. Configure systemd
cat > /etc/systemd/system/claw.service <<EOF
[Unit]
Description=CLAW AI Agent
After=network.target

[Service]
Type=simple
User=claw
WorkingDirectory=/opt/claw
Environment="PATH=/opt/claw/venv/bin"
ExecStart=/opt/claw/venv/bin/uvicorn claw.web.app:app --host 0.0.0.0 --port 8000
Restart=always

[Install]
WantedBy=multi-user.target
EOF

systemctl enable claw
systemctl start claw

# 6. Configure Nginx
cat > /etc/nginx/sites-available/claw <<EOF
server {
    listen 80;
    server_name claw.yourdomain.com;
    
    location / {
        proxy_pass http://localhost:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
    }
}
EOF

ln -s /etc/nginx/sites-available/claw /etc/nginx/sites-enabled/
nginx -t && systemctl restart nginx

# 7. SSL with Let's Encrypt
certbot --nginx -d claw.yourdomain.com
```

### Deliverables

**Files:**
1. `claw/llm/providers.py` (~150 lines)
2. `claw/storage.py` (~200 lines)
3. `claw/cache.py` (~100 lines)
4. `claw/monitoring.py` (~80 lines)
5. `deploy/vps-setup.sh` - Deployment script
6. `deploy/systemd/claw.service` - Service config
7. `deploy/nginx/claw.conf` - Nginx config

**Est. Time:** 3-4 days (24-32 hours)

---

## 📋 Phase 4: Admin Dashboard (Week 4)

### Goals
- Tenant management UI
- Usage analytics
- Revenue metrics
- System health monitoring

### Tasks

#### 1. Admin Routes (Day 1 - 3 hours)

```python
# claw/web/admin_routes.py

@router.get("/admin/tenants")
async def list_tenants(
    user: User = Depends(require_admin),
    limit: int = 50,
    offset: int = 0
):
    """List all tenants with stats."""
    tenants = await query("""
        SELECT 
            t.*,
            COUNT(DISTINCT u.id) as user_count,
            COUNT(DISTINCT s.id) as session_count,
            SUM(CASE WHEN s.created_at > now() - interval '30 days' THEN 1 ELSE 0 END) as sessions_30d
        FROM tenants t
        LEFT JOIN users u ON u.tenant_id = t.id
        LEFT JOIN sessions s ON s.tenant_id = t.id
        GROUP BY t.id
        ORDER BY t.created_at DESC
        LIMIT $1 OFFSET $2
    """, limit, offset)
    return tenants

@router.post("/admin/tenants/{tenant_id}/suspend")
async def suspend_tenant(tenant_id: str, reason: str, user: User = Depends(require_admin)):
    """Suspend a tenant (payment failure, TOS violation)."""
    await execute("""
        UPDATE tenants 
        SET status = 'suspended',
            metadata = metadata || jsonb_build_object('suspend_reason', $2, 'suspended_by', $3),
            updated_at = now()
        WHERE id = $1
    """, tenant_id, reason, user.id)
    
    await log_audit_event(tenant_id, "tenant.suspended", {"reason": reason}, user.id)
    return {"status": "suspended"}

@router.get("/admin/analytics/mrr")
async def get_mrr(user: User = Depends(require_admin)):
    """Get Monthly Recurring Revenue."""
    mrr = await fetchval("""
        SELECT SUM(CASE
            WHEN plan = 'pro' THEN 29
            WHEN plan = 'enterprise' THEN 299
            ELSE 0
        END) as mrr
        FROM tenants
        WHERE status = 'active'
          AND stripe_subscription_status = 'active'
    """)
    return {"mrr": mrr or 0}

@router.get("/admin/analytics/churn")
async def get_churn(user: User = Depends(require_admin)):
    """Calculate churn rate."""
    # Churn = (customers lost this month) / (customers at start of month)
    # Implementation left as exercise
    pass
```

#### 2. Analytics Dashboard UI (Day 2-3 - 5 hours)

**Create:** `claw/web/static/admin.html`

**Features:**
- **Overview Cards:**
  - Total tenants
  - Active subscriptions
  - MRR (Monthly Recurring Revenue)
  - Churn rate

- **Tenant List:**
  - Search/filter
  - Sort by: created, usage, plan
  - Actions: view, suspend, delete

- **Charts:**
  - Revenue over time
  - New signups per week
  - Usage by tenant
  - Popular features

- **System Health:**
  - Database size
  - API response times
  - Error rate
  - LLM queue length

#### 3. Email Notifications (Day 4 - 2 hours)

```python
# claw/notifications.py

async def send_welcome_email(user: dict):
    """Send welcome email to new user."""
    # Use SendGrid, AWS SES, or Resend
    pass

async def send_quota_warning(tenant: dict, metric: str):
    """Warn tenant when approaching quota."""
    # Send at 80%, 90%, 95%
    pass

async def send_payment_failed(tenant: dict):
    """Notify when payment fails."""
    pass

async def send_trial_ending(tenant: dict):
    """Remind about trial ending soon."""
    pass
```

#### 4. Reporting (Day 4 - 2 hours)

```python
# Generate monthly reports

@router.get("/admin/reports/monthly")
async def monthly_report(year: int, month: int):
    """Generate monthly business report."""
    return {
        "period": f"{year}-{month:02d}",
        "new_tenants": ...,
        "churned_tenants": ...,
        "revenue": ...,
        "costs": ...,
        "profit": ...,
        "top_tenants": ...,
        "usage_stats": ...,
    }
```

#### 5. System Admin Tools (Day 5 - 2 hours)

```python
@router.post("/admin/system/reset-usage")
async def reset_all_usage():
    """Manually trigger monthly usage reset."""
    await reset_monthly_usage()
    
@router.post("/admin/system/cleanup")
async def cleanup_old_data():
    """Delete old sessions, logs, etc."""
    # Delete sessions older than 90 days
    # Archive old audit logs
    # Clean up orphaned files
```

### Deliverables

**Files:**
1. `claw/web/admin_routes.py` (~400 lines)
2. `claw/web/static/admin.html` (~500 lines)
3. `claw/notifications.py` (~150 lines)
4. `claw/reports.py` (~200 lines)

**Est. Time:** 3-4 days (24-32 hours)

---

## 📊 Timeline Summary

| Phase | Duration | Effort | Completion |
|-------|----------|--------|------------|
| Phase 1: Authentication | Week 1 | 16 hours | ✅ 100% |
| Phase 2: Billing | Week 2 | 16-24 hours | ⏳ 0% |
| Phase 3: Optimization | Week 3 | 24-32 hours | ⏳ 0% |
| Phase 4: Admin Dashboard | Week 4 | 24-32 hours | ⏳ 0% |

**Total:** 80-104 hours over 4 weeks

---

## 🎯 Success Criteria

### Phase 2 Complete When:
- [ ] Stripe integration working
- [ ] Can upgrade from free to pro
- [ ] Usage tracked correctly
- [ ] Quotas enforced
- [ ] Webhook handling tested
- [ ] Billing UI functional

### Phase 3 Complete When:
- [ ] LLM costs optimized
- [ ] Redis caching active
- [ ] Production deployment live
- [ ] <500ms p95 latency
- [ ] Monitoring dashboard working

### Phase 4 Complete When:
- [ ] Admin dashboard live
- [ ] Can view all tenants
- [ ] Can suspend/manage tenants
- [ ] Analytics working
- [ ] Email notifications sent

### Full SaaS Complete When:
- [x] Phase 1: Authentication ✅
- [ ] Phase 2: Billing
- [ ] Phase 3: Optimization
- [ ] Phase 4: Admin Dashboard
- [ ] 10+ beta users tested
- [ ] <1% error rate
- [ ] 95%+ uptime for 1 week

---

## 💰 Cost Estimates (Production)

### Monthly Costs (100 customers, 50% Pro, 50% Free)

**Infrastructure:**
- VPS (DigitalOcean): $20
- Neon PostgreSQL: $25
- Redis (Upstash): $10
- Storage (S3): $5
- Domain + SSL: $1
- **Subtotal: $61/month**

**LLM Costs (Pro customers only):**
- 50 Pro customers × 10M tokens/mo = 500M tokens/mo
- OpenAI gpt-4o-mini: $0.15 per 1M input, $0.60 per 1M output
- Assuming 60% input, 40% output
- Cost: (500M × 0.6 × $0.15/1M) + (500M × 0.4 × $0.60/1M) = $45 + $120 = $165/mo
- **Subtotal: $165/month**

**Total COGS: $226/month**

**Revenue:**
- 50 Pro customers × $29 = $1,450/month
- **Profit: $1,224/month (84% margin)**

**Break-even: 15-20 Pro customers**

---

## 🚀 Launch Plan

### Beta Launch (Week 5)
- [ ] Deploy to production
- [ ] Invite 10 beta users
- [ ] Collect feedback
- [ ] Fix critical bugs
- [ ] Iterate on UX

### Public Launch (Week 6)
- [ ] Product Hunt launch
- [ ] Blog post
- [ ] Social media
- [ ] Email existing users
- [ ] Monitor closely

### Growth (Months 2-3)
- [ ] Content marketing
- [ ] SEO optimization
- [ ] Paid ads (Google, Twitter)
- [ ] Partnerships
- [ ] Feature requests

---

**Ready to continue with Phase 2 (Billing) whenever you are!**

Estimate: 2-3 days to complete Phase 2
