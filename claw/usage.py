"""Usage tracking and quota enforcement for CLAW multi-tenant SaaS."""

from __future__ import annotations

from datetime import datetime

from .db import execute, fetchval, query_one


class QuotaExceededError(Exception):
    """Raised when tenant exceeds their quota."""

    def __init__(self, metric: str, limit: int, current: int):
        self.metric = metric
        self.limit = limit
        self.current = current
        super().__init__(f"{metric} quota exceeded: {current}/{limit}")


async def get_tenant(tenant_id: str) -> dict:
    """Get tenant with limits and usage."""
    tenant = await query_one(
        "SELECT * FROM tenants WHERE id = $1", tenant_id
    )
    if not tenant:
        raise ValueError(f"Tenant not found: {tenant_id}")
    return tenant


async def track_usage(tenant_id: str, metric: str, amount: int = 1) -> None:
    """
    Track usage and enforce limits.
    
    Args:
        tenant_id: Tenant ID
        metric: One of: sessions, memory_items, document_mb, llm_tokens
        amount: Amount to increment
        
    Raises:
        QuotaExceededError: If limit would be exceeded
    """
    tenant = await get_tenant(tenant_id)
    
    # Check if tenant is active
    if tenant["status"] not in ("active", "trial"):
        raise Exception(f"Tenant not active: {tenant['status']}")
    
    # Get limit and current usage
    limit = tenant["limits"].get(metric, -1)
    current = tenant["usage"].get(metric, 0)
    
    # Check limit (-1 means unlimited)
    if limit != -1 and current + amount > limit:
        raise QuotaExceededError(metric, limit, current + amount)
    
    # Increment usage
    await execute(
        """
        UPDATE tenants
        SET usage = jsonb_set(
            usage,
            $1::text[],
            to_jsonb(COALESCE((usage->>$2)::int, 0) + $3)
        ),
        updated_at = now()
        WHERE id = $4
        """,
        [metric],
        metric,
        amount,
        tenant_id,
    )


async def check_quota(tenant_id: str, metric: str, amount: int = 1) -> bool:
    """
    Check if tenant can use resources without exceeding quota.
    
    Returns:
        True if within quota, False if would exceed
    """
    try:
        tenant = await get_tenant(tenant_id)
        limit = tenant["limits"].get(metric, -1)
        current = tenant["usage"].get(metric, 0)
        
        # -1 means unlimited
        if limit == -1:
            return True
        
        return current + amount <= limit
    except Exception:
        return False


async def get_quota_status(tenant_id: str, metric: str) -> dict:
    """Get quota status for a specific metric."""
    tenant = await get_tenant(tenant_id)
    limit = tenant["limits"].get(metric, -1)
    current = tenant["usage"].get(metric, 0)
    
    return {
        "metric": metric,
        "current": current,
        "limit": limit,
        "unlimited": limit == -1,
        "percentage": (current / limit * 100) if limit > 0 else 0,
        "remaining": (limit - current) if limit > 0 else -1,
    }


async def reset_monthly_usage() -> int:
    """
    Reset monthly usage counters for all tenants.
    Should be run on the 1st of each month via cron.
    
    Returns:
        Number of tenants reset
    """
    # Create snapshot before reset
    await execute("""
        INSERT INTO usage_snapshots (
            tenant_id, snapshot_date,
            sessions_count, llm_tokens, document_mb
        )
        SELECT 
            id,
            CURRENT_DATE - interval '1 day',
            (usage->>'sessions')::int,
            (usage->>'llm_tokens')::int,
            (usage->>'document_mb')::numeric
        FROM tenants
        WHERE (usage->>'last_reset')::timestamptz < date_trunc('month', CURRENT_TIMESTAMP)
        ON CONFLICT (tenant_id, snapshot_date) DO NOTHING
    """)
    
    # Reset usage
    result = await execute(
        """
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
           OR (usage->>'last_reset')::timestamptz < date_trunc('month', CURRENT_TIMESTAMP)
        """
    )
    
    return result  # Number of rows updated


async def create_usage_snapshot(tenant_id: str, date: datetime | None = None):
    """Create a usage snapshot for analytics."""
    if date is None:
        date = datetime.now().date()
    
    await execute(
        """
        INSERT INTO usage_snapshots (
            tenant_id, snapshot_date,
            sessions_count, messages_count, memory_items_count,
            documents_count, document_mb, llm_tokens
        )
        SELECT
            $1,
            $2,
            COUNT(DISTINCT s.id),
            COUNT(DISTINCT m.id),
            COUNT(DISTINCT mem.id),
            COUNT(DISTINCT d.id),
            COALESCE(SUM(d.size_bytes) / 1048576.0, 0),
            COALESCE((SELECT (usage->>'llm_tokens')::int FROM tenants WHERE id = $1), 0)
        FROM tenants t
        LEFT JOIN sessions s ON s.tenant_id = t.id
        LEFT JOIN messages m ON m.tenant_id = t.id
        LEFT JOIN memories mem ON mem.tenant_id = t.id
        LEFT JOIN documents d ON d.tenant_id = t.id
        WHERE t.id = $1
        ON CONFLICT (tenant_id, snapshot_date)
        DO UPDATE SET
            sessions_count = EXCLUDED.sessions_count,
            messages_count = EXCLUDED.messages_count,
            memory_items_count = EXCLUDED.memory_items_count,
            documents_count = EXCLUDED.documents_count,
            document_mb = EXCLUDED.document_mb,
            llm_tokens = EXCLUDED.llm_tokens,
            created_at = now()
        """,
        tenant_id,
        date,
    )


async def get_usage_history(tenant_id: str, days: int = 30) -> list[dict]:
    """Get usage history for the last N days."""
    from .db import query
    
    return await query(
        """
        SELECT 
            snapshot_date,
            sessions_count,
            messages_count,
            memory_items_count,
            documents_count,
            document_mb,
            llm_tokens
        FROM usage_snapshots
        WHERE tenant_id = $1
          AND snapshot_date >= CURRENT_DATE - $2::int
        ORDER BY snapshot_date DESC
        """,
        tenant_id,
        days,
    )


async def get_approaching_quota(threshold: float = 0.8) -> list[dict]:
    """
    Get tenants approaching their quota (>= threshold%).
    
    Args:
        threshold: Percentage threshold (0.8 = 80%)
        
    Returns:
        List of tenants with their quota status
    """
    from .db import query
    
    return await query(
        """
        SELECT 
            id,
            name,
            plan,
            limits,
            usage,
            CASE 
                WHEN (limits->>'sessions_per_month')::int > 0 
                THEN (usage->>'sessions')::int::float / (limits->>'sessions_per_month')::int
                ELSE 0 
            END as sessions_pct,
            CASE 
                WHEN (limits->>'llm_tokens_per_month')::int > 0 
                THEN (usage->>'llm_tokens')::int::float / (limits->>'llm_tokens_per_month')::int
                ELSE 0 
            END as tokens_pct,
            CASE 
                WHEN (limits->>'document_mb')::int > 0 
                THEN (usage->>'document_mb')::float / (limits->>'document_mb')::int
                ELSE 0 
            END as storage_pct
        FROM tenants
        WHERE status = 'active'
          AND plan != 'free'
          AND (
              (CASE WHEN (limits->>'sessions_per_month')::int > 0 
               THEN (usage->>'sessions')::int::float / (limits->>'sessions_per_month')::int 
               ELSE 0 END) >= $1
           OR (CASE WHEN (limits->>'llm_tokens_per_month')::int > 0 
               THEN (usage->>'llm_tokens')::int::float / (limits->>'llm_tokens_per_month')::int 
               ELSE 0 END) >= $1
           OR (CASE WHEN (limits->>'document_mb')::int > 0 
               THEN (usage->>'document_mb')::float / (limits->>'document_mb')::int 
               ELSE 0 END) >= $1
          )
        ORDER BY sessions_pct DESC
        """,
        threshold,
    )
