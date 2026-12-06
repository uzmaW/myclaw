-- 008: Multi-tenant SaaS - Users, Tenants, API Keys, Billing
-- Apply with: docker compose exec -T db psql -U claw -d claw < scripts/migrations/008-saas-users-tenants.sql

-- Tenants table: Organizations/companies using CLAW
CREATE TABLE IF NOT EXISTS tenants (
    id TEXT PRIMARY KEY,  -- Slug like 'acme-corp' or UUID
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,  -- URL-safe identifier
    plan TEXT NOT NULL DEFAULT 'free' CHECK (plan IN ('free', 'pro', 'enterprise', 'custom')),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'trial', 'suspended', 'cancelled')),
    
    -- Stripe billing
    stripe_customer_id TEXT UNIQUE,
    stripe_subscription_id TEXT,
    stripe_subscription_status TEXT,
    
    -- Resource limits (JSON)
    limits JSONB NOT NULL DEFAULT '{
        "sessions_per_month": 10,
        "memory_items": 100,
        "document_mb": 10,
        "llm_tokens_per_month": 100000,
        "users": 1
    }'::jsonb,
    
    -- Current usage (reset monthly)
    usage JSONB NOT NULL DEFAULT '{
        "sessions": 0,
        "memory_items": 0,
        "document_mb": 0,
        "llm_tokens": 0,
        "last_reset": null
    }'::jsonb,
    
    -- Metadata
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    settings JSONB NOT NULL DEFAULT '{
        "llm_provider": "local",
        "llm_model": "Jan-v3.5-4B-Q4_K_XL",
        "openai_api_key": null,
        "anthropic_api_key": null
    }'::jsonb,
    
    trial_ends_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS tenants_status_idx ON tenants (status);
CREATE INDEX IF NOT EXISTS tenants_plan_idx ON tenants (plan);
CREATE INDEX IF NOT EXISTS tenants_stripe_customer_idx ON tenants (stripe_customer_id);

-- Users table: Individual users within tenants
CREATE TABLE IF NOT EXISTS users (
    id BIGSERIAL PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,  -- bcrypt
    name TEXT,
    avatar_url TEXT,
    
    role TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('owner', 'admin', 'member')),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'invited', 'suspended')),
    
    email_verified BOOLEAN NOT NULL DEFAULT false,
    email_verification_token TEXT,
    email_verification_expires_at TIMESTAMPTZ,
    
    password_reset_token TEXT,
    password_reset_expires_at TIMESTAMPTZ,
    
    last_login_at TIMESTAMPTZ,
    last_login_ip TEXT,
    
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    preferences JSONB NOT NULL DEFAULT '{
        "theme": "dark",
        "notifications": true
    }'::jsonb,
    
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS users_tenant_idx ON users (tenant_id, id);
CREATE INDEX IF NOT EXISTS users_email_idx ON users (email);
CREATE INDEX IF NOT EXISTS users_role_idx ON users (role);
CREATE INDEX IF NOT EXISTS users_status_idx ON users (status);

-- API Keys: Programmatic access to CLAW
CREATE TABLE IF NOT EXISTS api_keys (
    id TEXT PRIMARY KEY,  -- 'clawkey_...'
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    
    name TEXT NOT NULL,
    key_hash TEXT NOT NULL,  -- bcrypt hash of full key
    key_prefix TEXT NOT NULL,  -- First 8 chars for display: 'clawkey_abc...'
    
    scopes TEXT[] NOT NULL DEFAULT ARRAY['read', 'write'],  -- Permissions
    
    last_used_at TIMESTAMPTZ,
    last_used_ip TEXT,
    
    expires_at TIMESTAMPTZ,
    revoked BOOLEAN NOT NULL DEFAULT false,
    revoked_at TIMESTAMPTZ,
    revoked_reason TEXT,
    
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS api_keys_tenant_idx ON api_keys (tenant_id);
CREATE INDEX IF NOT EXISTS api_keys_prefix_idx ON api_keys (key_prefix);
CREATE INDEX IF NOT EXISTS api_keys_revoked_idx ON api_keys (revoked) WHERE NOT revoked;

-- Invitations: Invite users to tenants
CREATE TABLE IF NOT EXISTS invitations (
    id TEXT PRIMARY KEY,  -- UUID
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    
    email TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('admin', 'member')),
    
    token TEXT NOT NULL UNIQUE,  -- Secure random token
    expires_at TIMESTAMPTZ NOT NULL,
    
    accepted_at TIMESTAMPTZ,
    accepted_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    
    invited_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS invitations_tenant_idx ON invitations (tenant_id);
CREATE INDEX IF NOT EXISTS invitations_email_idx ON invitations (email);
CREATE INDEX IF NOT EXISTS invitations_token_idx ON invitations (token);

-- Audit log: Track security-relevant events
CREATE TABLE IF NOT EXISTS audit_log (
    id BIGSERIAL PRIMARY KEY,
    tenant_id TEXT REFERENCES tenants(id) ON DELETE CASCADE,
    user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    
    event_type TEXT NOT NULL,  -- 'user.login', 'tenant.created', 'api_key.created', etc.
    event_data JSONB NOT NULL DEFAULT '{}'::jsonb,
    
    ip_address TEXT,
    user_agent TEXT,
    
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS audit_log_tenant_idx ON audit_log (tenant_id, created_at DESC);
CREATE INDEX IF NOT EXISTS audit_log_user_idx ON audit_log (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS audit_log_event_type_idx ON audit_log (event_type, created_at DESC);

-- Billing events: Track subscription changes
CREATE TABLE IF NOT EXISTS billing_events (
    id BIGSERIAL PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    
    event_type TEXT NOT NULL,  -- 'subscription.created', 'payment.succeeded', etc.
    stripe_event_id TEXT UNIQUE,
    
    amount_cents INTEGER,
    currency TEXT DEFAULT 'usd',
    
    event_data JSONB NOT NULL DEFAULT '{}'::jsonb,
    
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS billing_events_tenant_idx ON billing_events (tenant_id, created_at DESC);
CREATE INDEX IF NOT EXISTS billing_events_stripe_idx ON billing_events (stripe_event_id);

-- Usage snapshots: Track usage over time for analytics
CREATE TABLE IF NOT EXISTS usage_snapshots (
    id BIGSERIAL PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    
    snapshot_date DATE NOT NULL,
    
    sessions_count INTEGER NOT NULL DEFAULT 0,
    messages_count INTEGER NOT NULL DEFAULT 0,
    memory_items_count INTEGER NOT NULL DEFAULT 0,
    documents_count INTEGER NOT NULL DEFAULT 0,
    document_mb NUMERIC NOT NULL DEFAULT 0,
    llm_tokens INTEGER NOT NULL DEFAULT 0,
    
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    
    UNIQUE (tenant_id, snapshot_date)
);

CREATE INDEX IF NOT EXISTS usage_snapshots_tenant_date_idx ON usage_snapshots (tenant_id, snapshot_date DESC);

-- Function: Create snapshot of current usage
CREATE OR REPLACE FUNCTION create_usage_snapshot(p_tenant_id TEXT, p_date DATE DEFAULT CURRENT_DATE)
RETURNS void AS $$
BEGIN
    INSERT INTO usage_snapshots (
        tenant_id, snapshot_date,
        sessions_count, messages_count, memory_items_count,
        documents_count, document_mb, llm_tokens
    )
    SELECT
        p_tenant_id,
        p_date,
        COUNT(DISTINCT s.id),
        COUNT(DISTINCT m.id),
        COUNT(DISTINCT mem.id),
        COUNT(DISTINCT d.id),
        COALESCE(SUM(d.size_bytes) / 1048576.0, 0),  -- Convert bytes to MB
        COALESCE((SELECT (usage->>'llm_tokens')::int FROM tenants WHERE id = p_tenant_id), 0)
    FROM tenants t
    LEFT JOIN sessions s ON s.tenant_id = t.id
    LEFT JOIN messages m ON m.tenant_id = t.id
    LEFT JOIN memories mem ON mem.tenant_id = t.id
    LEFT JOIN documents d ON d.tenant_id = t.id
    WHERE t.id = p_tenant_id
    ON CONFLICT (tenant_id, snapshot_date)
    DO UPDATE SET
        sessions_count = EXCLUDED.sessions_count,
        messages_count = EXCLUDED.messages_count,
        memory_items_count = EXCLUDED.memory_items_count,
        documents_count = EXCLUDED.documents_count,
        document_mb = EXCLUDED.document_mb,
        llm_tokens = EXCLUDED.llm_tokens,
        created_at = now();
END;
$$ LANGUAGE plpgsql;

-- Function: Reset monthly usage counters
CREATE OR REPLACE FUNCTION reset_monthly_usage()
RETURNS void AS $$
BEGIN
    UPDATE tenants
    SET usage = jsonb_build_object(
        'sessions', 0,
        'memory_items', 0,
        'document_mb', 0,
        'llm_tokens', 0,
        'last_reset', CURRENT_TIMESTAMP
    ),
    updated_at = now()
    WHERE (usage->>'last_reset')::timestamptz IS NULL
       OR (usage->>'last_reset')::timestamptz < date_trunc('month', CURRENT_TIMESTAMP);
END;
$$ LANGUAGE plpgsql;

-- Trigger: Update tenants.updated_at
CREATE OR REPLACE FUNCTION update_tenant_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER tenants_updated_at BEFORE UPDATE ON tenants
    FOR EACH ROW EXECUTE FUNCTION update_tenant_updated_at();

-- Trigger: Update users.updated_at
CREATE OR REPLACE FUNCTION update_user_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER users_updated_at BEFORE UPDATE ON users
    FOR EACH ROW EXECUTE FUNCTION update_user_updated_at();

-- Create default 'default' tenant for existing data
INSERT INTO tenants (id, name, slug, plan, status)
VALUES ('default', 'Default Organization', 'default', 'enterprise', 'active')
ON CONFLICT (id) DO NOTHING;

-- Grant permissions to claw_app role
GRANT SELECT, INSERT, UPDATE, DELETE ON tenants TO claw_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON users TO claw_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON api_keys TO claw_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON invitations TO claw_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON audit_log TO claw_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON billing_events TO claw_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON usage_snapshots TO claw_app;
GRANT USAGE, SELECT ON SEQUENCE users_id_seq TO claw_app;
GRANT USAGE, SELECT ON SEQUENCE audit_log_id_seq TO claw_app;
GRANT USAGE, SELECT ON SEQUENCE billing_events_id_seq TO claw_app;
GRANT USAGE, SELECT ON SEQUENCE usage_snapshots_id_seq TO claw_app;

-- Comments for documentation
COMMENT ON TABLE tenants IS 'Organizations/companies using CLAW';
COMMENT ON TABLE users IS 'Individual users within tenants';
COMMENT ON TABLE api_keys IS 'API keys for programmatic access';
COMMENT ON TABLE invitations IS 'Pending user invitations';
COMMENT ON TABLE audit_log IS 'Security audit trail';
COMMENT ON TABLE billing_events IS 'Stripe billing events';
COMMENT ON TABLE usage_snapshots IS 'Daily usage metrics for analytics';
