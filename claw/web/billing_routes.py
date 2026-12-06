"""Billing HTTP routes for CLAW multi-tenant SaaS."""

from __future__ import annotations

import os

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from ..auth import User, get_current_user, log_audit_event, require_admin
from ..billing import (
    PLANS,
    create_checkout_session,
    create_customer_portal_session,
    get_tenant_usage,
    process_webhook,
)
from ..usage import get_quota_status, get_usage_history

router = APIRouter(prefix="/billing", tags=["billing"])


class CheckoutRequest(BaseModel):
    plan: str  # 'pro' or 'enterprise'


class UsageResponse(BaseModel):
    plan: str
    limits: dict
    usage: dict
    percentages: dict


@router.get("/plans")
async def list_plans():
    """Get available pricing plans."""
    return {
        "plans": [
            {
                "id": plan_id,
                "name": plan_data["name"],
                "price": plan_data["price"],
                "limits": plan_data["limits"],
            }
            for plan_id, plan_data in PLANS.items()
        ]
    }


@router.post("/checkout")
async def create_checkout(
    request: Request,
    data: CheckoutRequest,
    current_user: User = Depends(get_current_user),
):
    """Create Stripe checkout session for plan upgrade."""
    if data.plan not in ["pro", "enterprise"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid plan. Must be 'pro' or 'enterprise'",
        )

    try:
        base_url = str(request.base_url).rstrip("/")
        checkout_url = await create_checkout_session(
            tenant_id=current_user.tenant_id,
            plan=data.plan,
            success_url=f"{base_url}/billing?success=true",
            cancel_url=f"{base_url}/billing?cancelled=true",
            customer_email=current_user.email,
        )

        await log_audit_event(
            tenant_id=current_user.tenant_id,
            event_type="billing.checkout_created",
            event_data={"plan": data.plan},
            user_id=current_user.id,
        )

        return {"checkout_url": checkout_url}

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create checkout: {str(e)}",
        )


@router.get("/portal")
async def customer_portal(
    request: Request,
    current_user: User = Depends(get_current_user),
):
    """Get Stripe customer portal URL for subscription management."""
    try:
        base_url = str(request.base_url).rstrip("/")
        portal_url = await create_customer_portal_session(
            tenant_id=current_user.tenant_id,
            return_url=f"{base_url}/billing",
        )
        return {"portal_url": portal_url}
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create portal session: {str(e)}",
        )


@router.get("/usage", response_model=UsageResponse)
async def get_usage(current_user: User = Depends(get_current_user)):
    """Get current usage and limits for tenant."""
    return await get_tenant_usage(current_user.tenant_id)


@router.get("/usage/history")
async def get_usage_hist(
    days: int = 30,
    current_user: User = Depends(get_current_user),
):
    """Get usage history for the last N days."""
    history = await get_usage_history(current_user.tenant_id, days)
    return {"history": history}


@router.get("/quota/{metric}")
async def get_quota(
    metric: str,
    current_user: User = Depends(get_current_user),
):
    """Get quota status for a specific metric."""
    if metric not in ["sessions", "memory_items", "document_mb", "llm_tokens"]:
        raise HTTPException(status_code=400, detail="Invalid metric")
    return await get_quota_status(current_user.tenant_id, metric)


@router.post("/webhook")
async def stripe_webhook(request: Request):
    """Handle Stripe webhook events."""
    payload = await request.body()
    sig_header = request.headers.get("stripe-signature")
    webhook_secret = os.getenv("STRIPE_WEBHOOK_SECRET")

    if not webhook_secret:
        raise HTTPException(status_code=500, detail="Webhook secret not configured")

    try:
        event = stripe.Webhook.construct_event(payload, sig_header, webhook_secret)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid signature")

    result = await process_webhook(event["type"], event["data"]["object"])
    return result


@router.get("/admin/revenue/mrr")
async def get_mrr(user: User = Depends(require_admin)):
    """Get Monthly Recurring Revenue (admin only)."""
    from ..db import fetchval
    mrr = await fetchval("""
        SELECT SUM(CASE WHEN plan = 'pro' THEN 29 WHEN plan = 'enterprise' THEN 299 ELSE 0 END)
        FROM tenants WHERE status = 'active' AND stripe_subscription_status = 'active'
    """)
    return {"mrr": mrr or 0, "currency": "usd"}
