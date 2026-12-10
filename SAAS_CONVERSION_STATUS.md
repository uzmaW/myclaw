# CLAW Multi-Tenant SaaS Conversion - Status Report

**Date:** December 6, 2026 15:26 UTC+5  
**Status:** Phase 1 (Authentication) In Progress  
**Completion:** 30% (Database + Auth Module Complete)

---

## ✅ Completed

### 1. Git Commit: Semantic Search ✅
**Commit:** `0d696dc` - "feat: Add semantic search with Neon PostgreSQL + pgvector"
- 16 files changed, 3,602 insertions
- Production deployment complete
- All 22/22 learn-mcp tutorial steps finished

### 2. Multi-Tenant Planning ✅
**File:** `MULTI_TENANT_SAAS_PLAN.md` (597 lines)

**Architecture Chosen:** Standalone SaaS (Option 1)
- Independent service with own authentication
- Neon PostgreSQL for data
- OpenAI API or local llama.cpp for LLM
- VPS deployment initially, K8s later

**Pricing Strategy:**
- **Free:** $0 - 10 sessions/month, 100K tokens
- **Pro:** $29/month - 500 sessions, 10M tokens
- **Enterprise:** $299/month - Unlimited
- **Target margin:** 45-70%

### 3. Database Migration ✅
**File:** `scripts/migrations/008-saas-users-tenants.sql` (302 lines)

**Tables Created:**
1. ✅ `tenants` - Organizations/companies (plan, limits, usage, Stripe IDs)
2. ✅ `users` - Individual users (email, password_hash, role)
3. ✅ `api_keys` - Programmatic access (clawkey_...)
4. ✅ `invitations` - Invite users to tenants
5. ✅ `audit_log` - Security audit trail
6. ✅ `billing_events` - Stripe webhook events
7. ✅ `usage_snapshots` - Daily usage metrics

**Applied to Neon:** ✅ All tables created successfully

**Functions:**
- `create_usage_snapshot()` - Daily usage tracking
- `reset_monthly_usage()` - Reset counters
- Triggers for `updated_at` timestamps

### 4. Authentication Module ✅
**File:** `claw/auth.py` (337 lines)

**Features:**
- ✅ Password hashing (bcrypt)
- ✅ JWT tokens (HS256, 24h expiry)
- ✅ User authentication
- ✅ Role-based access control (owner/admin/member)
- ✅ API key generation and verification
- ✅ Audit logging
- ✅ FastAPI dependencies (get_current_user, require_admin, etc.)

**Security:**
- Passwords: bcrypt with 12 rounds
- JWT: HS256 with 24-hour expiry
- API keys: bcrypt hash, prefix `clawkey_`
- Role checks: owner, admin, member
- Tenant status checks: active, trial, suspended

---

## 🚧 In Progress

### 5. Auth Routes (Next)
**File:** `claw/web/auth_routes.py` (To Create)

**Endpoints to implement:**
- `POST /auth/signup` - Register new tenant + owner user
- `POST /auth/login` - Authenticate and get JWT
- `POST /auth/logout` - Invalidate token (optional)
- `POST /auth/refresh` - Refresh JWT token
- `GET /auth/me` - Get current user info
- `POST /auth/forgot-password` - Send reset email
- `POST /auth/reset-password` - Reset with token
- `POST /auth/verify-email` - Verify email with token

### 6. Web UI Updates (Next)
**Files to update:**
- `claw/web/static/index.html` - Add login form
- `claw/web/app.py` - Add auth middleware

**UI Components needed:**
- Login form
- Signup form
- Tenant switcher (if user in multiple tenants)
- User menu (profile, logout)
- API keys management

---

## 📋 TODO (Remaining Work)

### Phase 1: Authentication (This Week)

**Day 1-2:**
- [ ] Install dependencies: `passlib[bcrypt]`, `python-jose[cryptography]`, `python-multipart`
- [ ] Create `claw/web/auth_routes.py` with signup/login endpoints
- [ ] Update `claw/web/app.py` to include auth routes
- [ ] Add middleware to inject tenant_id from JWT
- [ ] Update all existing endpoints to require authentication

**Day 3-4:**
- [ ] Create login UI (HTML/JS in static files)
- [ ] Create signup UI with tenant creation
- [ ] Update chat UI to show tenant name
- [ ] Add user menu with logout

**Day 5-7:**
- [ ] Testing: Create 3 test tenants
- [ ] Testing: Verify tenant isolation
- [ ] Testing: Try all existing features with auth
- [ ] Deploy to staging
- [ ] Update documentation

### Phase 2: Billing (Week 2)

- [ ] Create Stripe account
- [ ] Create `claw/billing.py` module
- [ ] Add `/billing` endpoints (checkout, portal, webhooks)
- [ ] Add usage tracking in tools
- [ ] Add quota enforcement
- [ ] Create billing UI
- [ ] Test with Stripe test mode
- [ ] Deploy to staging

### Phase 3: Resource Optimization (Week 3)

- [ ] Decide on LLM provider (local vs OpenAI)
- [ ] Implement storage quotas
- [ ] Add Redis for session cache
- [ ] Optimize database queries
- [ ] Add monitoring (Prometheus/Grafana)
- [ ] Load testing
- [ ] Deploy to production

### Phase 4: Admin Dashboard (Week 4)

- [ ] Create admin routes
- [ ] Add tenant list/search
- [ ] Add usage analytics
- [ ] Add revenue metrics (MRR, churn)
- [ ] Add system health dashboard
- [ ] Deploy to production

---

## 🗂️ File Structure (New/Modified)

```
claw/
  auth.py                                    ✅ NEW (337 lines)
  billing.py                                 ⏳ TODO
  usage.py                                   ⏳ TODO
  storage.py                                 ⏳ TODO
  
  web/
    auth_routes.py                           ⏳ TODO
    billing_routes.py                        ⏳ TODO
    admin_routes.py                          ⏳ TODO
    app.py                                   📝 UPDATE (add auth middleware)
    
    static/
      login.html                             ⏳ TODO
      signup.html                            ⏳ TODO
      billing.html                           ⏳ TODO
      
scripts/
  migrations/
    008-saas-users-tenants.sql               ✅ NEW (302 lines)

docs/
  MULTI_TENANT_SAAS_PLAN.md                  ✅ NEW (597 lines)
  SAAS_CONVERSION_STATUS.md                  ✅ NEW (this file)
```

---

## 📊 Database Schema

### Core Multi-Tenancy

```sql
tenants (id, name, slug, plan, status, stripe_*, limits, usage, settings)
  ├── users (id, tenant_id, email, password_hash, role, status)
  ├── api_keys (id, tenant_id, name, key_hash, scopes, expires_at)
  ├── invitations (id, tenant_id, email, role, token, expires_at)
  ├── audit_log (id, tenant_id, user_id, event_type, event_data)
  ├── billing_events (id, tenant_id, event_type, stripe_event_id, amount)
  └── usage_snapshots (id, tenant_id, snapshot_date, metrics)
```

### Existing Tables (Already Tenant-Isolated)

```sql
sessions (id, tenant_id, title, created_at)
messages (id, tenant_id, session_id, role, content, tool_calls)
memories (id, tenant_id, content, embedding, hits)
documents (id, tenant_id, path, filename, kind, status)
chunks (id, tenant_id, document_id, chunk_index, content, embedding)
tool_events (id, tenant_id, session_id, tool, arguments, result)
```

All existing tables already have:
- `tenant_id` column with default `'default'`
- Row-Level Security (RLS) policies
- Tenant-scoped indexes

---

## 🔐 Authentication Flow

### 1. Signup
```
User submits email/password/company name
  → Create tenant record (slug, plan='free')
  → Create user record (role='owner')
  → Send verification email
  → Return JWT token
  → Log audit event
```

### 2. Login
```
User submits email/password
  → Verify password hash
  → Check user status (active)
  → Check tenant status (active/trial)
  → Update last_login_at
  → Return JWT token
  → Log audit event
```

### 3. API Request
```
Request with Authorization: Bearer <token>
  → Extract token
  → Verify JWT signature
  → Check expiry
  → Load user from database
  → Check user/tenant status
  → Set app.tenant_id for RLS
  → Execute handler
  → Return response
```

---

## 🎯 Success Criteria

### Phase 1 (Authentication) - Week 1
- [ ] 3 test tenants created
- [ ] All endpoints require authentication
- [ ] Login/signup UI working
- [ ] Tenant isolation verified
- [ ] Can switch between test tenants
- [ ] Existing features work with auth

### Phase 2 (Billing) - Week 2
- [ ] Stripe integration complete
- [ ] Can upgrade from free to pro
- [ ] Usage tracked correctly
- [ ] Quotas enforced
- [ ] Webhook handling tested

### Phase 3 (Optimization) - Week 3
- [ ] Production deployment live
- [ ] 10 beta users signed up
- [ ] <1% error rate
- [ ] <500ms p95 latency

### Phase 4 (Admin) - Week 4
- [ ] Admin dashboard live
- [ ] Can view all tenants
- [ ] Can suspend tenants
- [ ] Usage analytics working

---

## 💰 Unit Economics (Target)

### Per Pro Customer ($29/month)

**Revenue:** $29

**COGS:**
- LLM: $3-10 (OpenAI API, 10M tokens)
- Database: $5 (Neon PostgreSQL)
- Storage: $1 (S3/R2, 1 GB)
- Hosting: $0.50 (VPS share)
- **Total COGS: $9.50-16.50**

**Gross Margin: 43-67%**

**Break-even:** ~100 Pro customers ($2,900 MRR) covers $1,500 hosting + $1,000 development time

---

## 🚀 Deployment Plan

### Week 1: Dev + Staging
```bash
# Local development
docker compose up -d
python -m claw.web

# Deploy to staging (DigitalOcean VPS)
git push staging main
./deploy-staging.sh
```

### Week 3: Production
```bash
# Production VPS
- Domain: claw.ai or similar
- SSL: Let's Encrypt
- Reverse proxy: Nginx
- Process manager: systemd
- Database: Neon PostgreSQL
- Storage: S3/R2
```

### Month 2: Scale
```bash
# Add monitoring
- Prometheus + Grafana
- Sentry for errors
- LogDNA for logs

# Optimize
- Redis for sessions
- CDN for static files
- Database query optimization
```

---

## 📚 Dependencies to Install

```bash
# Phase 1: Authentication
pip install passlib[bcrypt]        # Password hashing
pip install python-jose[cryptography]  # JWT tokens
pip install python-multipart       # Form data parsing

# Phase 2: Billing
pip install stripe                 # Stripe API

# Phase 3: Optimization
pip install redis                  # Session cache
pip install boto3                  # S3 storage
pip install prometheus-client      # Metrics

# Production
pip install gunicorn              # WSGI server
pip install uvicorn[standard]     # ASGI server
pip install sentry-sdk            # Error tracking
```

---

## 🔄 Next Actions

**Immediate (Today):**
1. Install auth dependencies
2. Create `auth_routes.py` with signup/login
3. Test locally with 2 tenants
4. Update README with new setup instructions

**Tomorrow:**
1. Build login/signup UI
2. Update existing endpoints to require auth
3. Test all features with auth enabled
4. Write migration guide for existing users

**This Week:**
1. Complete Phase 1 (Authentication)
2. Deploy to staging
3. Invite 3 beta testers
4. Start Phase 2 (Billing)

---

**Status:** Ready for Phase 1 implementation! Database and auth module are complete, now need to wire up the HTTP routes and UI.

**Next Command:**
```bash
cd /mnt/workingdir/piaic_projects/claw
pip install passlib[bcrypt] python-jose[cryptography] python-multipart
```

Then create `claw/web/auth_routes.py` with signup/login endpoints.
