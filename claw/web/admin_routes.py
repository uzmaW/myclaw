"""Admin dashboard HTTP routes for CLAW multi-tenant SaaS."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth import User, log_audit_event, require_admin
from ..db import execute, fetchval, query, query_one

router = APIRouter(prefix="/admin", tags=["admin"])


class SuspendRequest(BaseModel):
    reason: str


@router.get("/tenants")
async def list_tenants(
    limit: int = 50,
    offset: int = 0,
    status: str | None = None,
    plan: str | None = None,
    user: User = Depends(require_admin),
):
    """List all tenants with stats (admin only)."""
    where_clauses = []
    params = []
    param_idx = 1

    if status:
        where_clauses.append(f"t.status = ${param_idx}")
        params.append(status)
        param_idx += 1

    if plan:
        where_clauses.append(f"t.plan = ${param_idx}")
        params.append(plan)
        param_idx += 1

    where_sql = "WHERE " + " AND ".join(where_clauses) if where_clauses else ""

    tenants = await query(
        f"""
        SELECT 
            t.*,
            COUNT(DISTINCT u.id) as user_count,
            COUNT(DISTINCT s.id) as session_count,
            COUNT(DISTINCT CASE WHEN s.created_at > now() - interval '30 days' THEN s.id END) as sessions_30d,
            MAX(s.created_at) as last_activity
        FROM tenants t
        LEFT JOIN users u ON u.tenant_id = t.id
        LEFT JOIN sessions s ON s.tenant_id = t.id
        {where_sql}
        GROUP BY t.id
        ORDER BY t.created_at DESC
        LIMIT ${param_idx} OFFSET ${param_idx + 1}
        """,
        *params,
        limit,
        offset,
    )

    total = await fetchval(f"SELECT COUNT(*) FROM tenants t {where_sql}", *params)

    return {
        "tenants": tenants,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/tenants/{tenant_id}")
async def get_tenant_detail(
    tenant_id: str,
    user: User = Depends(require_admin),
):
    """Get detailed tenant information (admin only)."""
    tenant = await query_one(
        """
        SELECT 
            t.*,
            COUNT(DISTINCT u.id) as user_count,
            COUNT(DISTINCT s.id) as session_count,
            COUNT(DISTINCT m.id) as memory_count,
            COUNT(DISTINCT d.id) as document_count
        FROM tenants t
        LEFT JOIN users u ON u.tenant_id = t.id
        LEFT JOIN sessions s ON s.tenant_id = t.id
        LEFT JOIN memories m ON m.tenant_id = t.id
        LEFT JOIN documents d ON d.tenant_id = t.id
        WHERE t.id = $1
        GROUP BY t.id
        """,
        tenant_id,
    )

    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    # Get recent users
    users = await query(
        """
        SELECT id, email, name, role, status, last_login_at, created_at
        FROM users
        WHERE tenant_id = $1
        ORDER BY created_at DESC
        LIMIT 10
        """,
        tenant_id,
    )

    # Get recent activity
    recent_sessions = await query(
        """
        SELECT id, title, created_at, updated_at
        FROM sessions
        WHERE tenant_id = $1
        ORDER BY updated_at DESC
        LIMIT 10
        """,
        tenant_id,
    )

    return {
        "tenant": tenant,
        "users": users,
        "recent_sessions": recent_sessions,
    }


@router.post("/tenants/{tenant_id}/suspend")
async def suspend_tenant(
    tenant_id: str,
    data: SuspendRequest,
    user: User = Depends(require_admin),
):
    """Suspend a tenant (admin only)."""
    await execute(
        """
        UPDATE tenants
        SET status = 'suspended',
            metadata = metadata || jsonb_build_object('suspend_reason', $2, 'suspended_by', $3),
            updated_at = now()
        WHERE id = $1
        """,
        tenant_id,
        data.reason,
        user.id,
    )

    await log_audit_event(
        tenant_id=tenant_id,
        event_type="tenant.suspended",
        event_data={"reason": data.reason},
        user_id=user.id,
    )

    return {"status": "suspended"}


@router.post("/tenants/{tenant_id}/activate")
async def activate_tenant(
    tenant_id: str,
    user: User = Depends(require_admin),
):
    """Activate a suspended tenant (admin only)."""
    await execute(
        """
        UPDATE tenants
        SET status = 'active',
            metadata = metadata - 'suspend_reason' - 'suspended_by',
            updated_at = now()
        WHERE id = $1
        """,
        tenant_id,
    )

    await log_audit_event(
        tenant_id=tenant_id,
        event_type="tenant.activated",
        user_id=user.id,
    )

    return {"status": "active"}


@router.get("/analytics/overview")
async def get_analytics_overview(user: User = Depends(require_admin)):
    """Get overall analytics overview (admin only)."""
    # Total tenants by status
    tenant_stats = await query(
        """
        SELECT status, COUNT(*) as count
        FROM tenants
        GROUP BY status
        """
    )

    # Total tenants by plan
    plan_stats = await query(
        """
        SELECT plan, COUNT(*) as count
        FROM tenants
        WHERE status = 'active'
        GROUP BY plan
        """
    )

    # MRR
    mrr = await fetchval(
        """
        SELECT SUM(CASE
            WHEN plan = 'pro' THEN 29
            WHEN plan = 'enterprise' THEN 299
            ELSE 0
        END)
        FROM tenants
        WHERE status = 'active' AND stripe_subscription_status = 'active'
        """
    )

    # New signups (last 30 days)
    new_signups = await fetchval(
        """
        SELECT COUNT(*)
        FROM tenants
        WHERE created_at > now() - interval '30 days'
        """
    )

    # Churn (cancelled in last 30 days)
    churned = await fetchval(
        """
        SELECT COUNT(*)
        FROM tenants
        WHERE status = 'cancelled'
          AND updated_at > now() - interval '30 days'
        """
    )

    return {
        "tenant_stats": tenant_stats,
        "plan_stats": plan_stats,
        "mrr": mrr or 0,
        "new_signups_30d": new_signups,
        "churned_30d": churned,
        "churn_rate": (churned / new_signups * 100) if new_signups > 0 else 0,
    }


@router.get("/analytics/growth")
async def get_growth_analytics(
    days: int = 90,
    user: User = Depends(require_admin),
):
    """Get growth analytics over time (admin only)."""
    growth = await query(
        """
        SELECT 
            DATE(created_at) as date,
            COUNT(*) as signups,
            SUM(COUNT(*)) OVER (ORDER BY DATE(created_at)) as cumulative
        FROM tenants
        WHERE created_at > now() - $1::int * interval '1 day'
        GROUP BY DATE(created_at)
        ORDER BY date
        """,
        days,
    )

    return {"growth": growth}


@router.get("/analytics/usage")
async def get_usage_analytics(user: User = Depends(require_admin)):
    """Get aggregate usage statistics (admin only)."""
    usage = await query_one(
        """
        SELECT 
            SUM((usage->>'sessions')::int) as total_sessions,
            SUM((usage->>'memory_items')::int) as total_memories,
            SUM((usage->>'llm_tokens')::int) as total_tokens,
            SUM((usage->>'document_mb')::numeric) as total_storage_mb
        FROM tenants
        WHERE status = 'active'
        """
    )

    # Top users by usage
    top_tenants = await query(
        """
        SELECT 
            id,
            name,
            plan,
            (usage->>'sessions')::int as sessions,
            (usage->>'llm_tokens')::int as tokens
        FROM tenants
        WHERE status = 'active'
        ORDER BY (usage->>'sessions')::int DESC
        LIMIT 10
        """
    )

    return {
        "aggregate": usage,
        "top_tenants": top_tenants,
    }


@router.get("/analytics/revenue")
async def get_revenue_analytics(user: User = Depends(require_admin)):
    """Get revenue analytics (admin only)."""
    # MRR by plan
    mrr_by_plan = await query(
        """
        SELECT 
            plan,
            COUNT(*) as customers,
            SUM(CASE
                WHEN plan = 'pro' THEN 29
                WHEN plan = 'enterprise' THEN 299
                ELSE 0
            END) as revenue
        FROM tenants
        WHERE status = 'active' AND stripe_subscription_status = 'active'
        GROUP BY plan
        """
    )

    # Recent payments
    recent_payments = await query(
        """
        SELECT 
            t.name as tenant_name,
            be.amount_cents,
            be.created_at
        FROM billing_events be
        JOIN tenants t ON t.id = be.tenant_id
        WHERE be.event_type = 'payment.succeeded'
        ORDER BY be.created_at DESC
        LIMIT 20
        """
    )

    return {
        "mrr_by_plan": mrr_by_plan,
        "recent_payments": recent_payments,
    }


@router.get("/system/health")
async def get_system_health(user: User = Depends(require_admin)):
    """Get system health metrics (admin only)."""
    # Database size
    db_size = await fetchval("SELECT pg_database_size(current_database())")

    # Table sizes
    table_sizes = await query(
        """
        SELECT 
            schemaname,
            tablename,
            pg_size_pretty(pg_total_relation_size(schemaname||'.'||tablename)) as size
        FROM pg_tables
        WHERE schemaname = 'public'
        ORDER BY pg_total_relation_size(schemaname||'.'||tablename) DESC
        LIMIT 10
        """
    )

    # Recent errors (from audit log)
    recent_errors = await query(
        """
        SELECT 
            tenant_id,
            event_type,
            event_data,
            created_at
        FROM audit_log
        WHERE event_type LIKE '%error%' OR event_type LIKE '%failed%'
        ORDER BY created_at DESC
        LIMIT 20
        """
    )

    return {
        "database_size_bytes": db_size,
        "database_size_pretty": f"{db_size / (1024**3):.2f} GB",
        "table_sizes": table_sizes,
        "recent_errors": recent_errors,
    }
