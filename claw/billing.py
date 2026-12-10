"""Stripe billing integration for CLAW multi-tenant SaaS."""

from __future__ import annotations

import os
from typing import Any

import stripe

from .config import settings
from .db import execute, fetchval, query_one

# Configure Stripe
stripe.api_key = os.getenv("STRIPE_SECRET_KEY", settings.stripe_secret_key if hasattr(settings, "stripe_secret_key") else None)

# Plan configuration
PLANS = {
    "free": {
        "name": "Free",
        "price": 0,
        "stripe_price_id": None,
        "limits": {
            "sessions_per_month": 10,
            "memory_items": 100,
            "document_mb": 10,
            "llm_tokens_per_month": 100000,
            "users": 1,
        },
    },
    "pro": {
        "name": "Professional",
        "price": 29,  # USD/month
        "stripe_price_id": os.getenv("STRIPE_PRICE_PRO"),
        "limits": {
            "sessions_per_month": 500,
            "memory_items": 10000,
            "document_mb": 1000,
            "llm_tokens_per_month": 10000000,
            "users": 5,
        },
    },
    "enterprise": {
        "name": "Enterprise",
        "price": 299,  # USD/month
        "stripe_price_id": os.getenv("STRIPE_PRICE_ENTERPRISE"),
        "limits": {
            "sessions_per_month": -1,  # unlimited
            "memory_items": -1,
            "document_mb": -1,
            "llm_tokens_per_month": -1,
            "users": -1,
        },
    },
}


async def get_or_create_stripe_customer(tenant_id: str, email: str) -> str:
    """Get existing Stripe customer or create new one."""
    tenant = await query_one("SELECT stripe_customer_id FROM tenants WHERE id = $1", tenant_id)

    if tenant and tenant["stripe_customer_id"]:
        return tenant["stripe_customer_id"]

    # Create new customer
    customer = stripe.Customer.create(
        email=email,
        metadata={"tenant_id": tenant_id},
    )

    # Save customer ID
    await execute(
        """
        UPDATE tenants
        SET stripe_customer_id = $1, updated_at = now()
        WHERE id = $2
        """,
        customer.id,
        tenant_id,
    )

    return customer.id


async def create_checkout_session(
    tenant_id: str,
    plan: str,
    success_url: str,
    cancel_url: str,
    customer_email: str,
) -> str:
    """Create Stripe checkout session for plan upgrade."""
    if plan not in PLANS or plan == "free":
        raise ValueError(f"Invalid plan: {plan}")

    plan_config = PLANS[plan]
    if not plan_config["stripe_price_id"]:
        raise ValueError(f"Stripe price ID not configured for plan: {plan}")

    # Get or create customer
    customer_id = await get_or_create_stripe_customer(tenant_id, customer_email)

    # Create checkout session
    session = stripe.checkout.Session.create(
        customer=customer_id,
        mode="subscription",
        line_items=[
            {
                "price": plan_config["stripe_price_id"],
                "quantity": 1,
            }
        ],
        success_url=success_url,
        cancel_url=cancel_url,
        metadata={
            "tenant_id": tenant_id,
            "plan": plan,
        },
    )

    return session.url


async def create_customer_portal_session(tenant_id: str, return_url: str) -> str:
    """Create Stripe customer portal session for subscription management."""
    tenant = await query_one(
        "SELECT stripe_customer_id FROM tenants WHERE id = $1", tenant_id
    )

    if not tenant or not tenant["stripe_customer_id"]:
        raise ValueError("No Stripe customer found for tenant")

    session = stripe.billing_portal.Session.create(
        customer=tenant["stripe_customer_id"],
        return_url=return_url,
    )

    return session.url


async def handle_checkout_completed(session_data: dict[str, Any]):
    """Handle successful checkout - activate subscription."""
    tenant_id = session_data["metadata"].get("tenant_id")
    plan = session_data["metadata"].get("plan")
    subscription_id = session_data.get("subscription")
    customer_id = session_data.get("customer")

    if not tenant_id or not plan:
        raise ValueError("Missing tenant_id or plan in session metadata")

    # Update tenant
    await execute(
        """
        UPDATE tenants
        SET stripe_customer_id = $1,
            stripe_subscription_id = $2,
            stripe_subscription_status = 'active',
            plan = $3,
            status = 'active',
            limits = $4::jsonb,
            updated_at = now()
        WHERE id = $5
        """,
        customer_id,
        subscription_id,
        plan,
        PLANS[plan]["limits"],
        tenant_id,
    )

    # Log billing event
    await execute(
        """
        INSERT INTO billing_events (tenant_id, event_type, stripe_event_id, amount_cents, event_data)
        VALUES ($1, 'subscription.created', $2, $3, $4)
        """,
        tenant_id,
        session_data.get("id"),
        PLANS[plan]["price"] * 100,
        session_data,
    )

    return {"status": "subscription_activated"}


async def handle_subscription_updated(subscription_data: dict[str, Any]):
    """Handle subscription update (plan change, renewal)."""
    customer_id = subscription_data.get("customer")
    subscription_id = subscription_data.get("id")
    status = subscription_data.get("status")

    # Find tenant by customer_id
    tenant = await query_one(
        "SELECT id FROM tenants WHERE stripe_customer_id = $1", customer_id
    )

    if not tenant:
        raise ValueError(f"No tenant found for customer: {customer_id}")

    # Update subscription status
    await execute(
        """
        UPDATE tenants
        SET stripe_subscription_id = $1,
            stripe_subscription_status = $2,
            updated_at = now()
        WHERE id = $3
        """,
        subscription_id,
        status,
        tenant["id"],
    )

    # Log event
    await execute(
        """
        INSERT INTO billing_events (tenant_id, event_type, event_data)
        VALUES ($1, 'subscription.updated', $2)
        """,
        tenant["id"],
        subscription_data,
    )

    return {"status": "subscription_updated"}


async def handle_subscription_deleted(subscription_data: dict[str, Any]):
    """Handle subscription cancellation - downgrade to free."""
    customer_id = subscription_data.get("customer")

    # Find tenant
    tenant = await query_one(
        "SELECT id FROM tenants WHERE stripe_customer_id = $1", customer_id
    )

    if not tenant:
        raise ValueError(f"No tenant found for customer: {customer_id}")

    # Downgrade to free plan
    await execute(
        """
        UPDATE tenants
        SET plan = 'free',
            stripe_subscription_status = 'cancelled',
            limits = $1::jsonb,
            updated_at = now()
        WHERE id = $2
        """,
        PLANS["free"]["limits"],
        tenant["id"],
    )

    # Log event
    await execute(
        """
        INSERT INTO billing_events (tenant_id, event_type, event_data)
        VALUES ($1, 'subscription.deleted', $2)
        """,
        tenant["id"],
        subscription_data,
    )

    return {"status": "subscription_cancelled"}


async def handle_invoice_payment_succeeded(invoice_data: dict[str, Any]):
    """Handle successful payment."""
    customer_id = invoice_data.get("customer")
    amount_paid = invoice_data.get("amount_paid")

    tenant = await query_one(
        "SELECT id FROM tenants WHERE stripe_customer_id = $1", customer_id
    )

    if tenant:
        await execute(
            """
            INSERT INTO billing_events (tenant_id, event_type, amount_cents, event_data)
            VALUES ($1, 'payment.succeeded', $2, $3)
            """,
            tenant["id"],
            amount_paid,
            invoice_data,
        )

    return {"status": "payment_recorded"}


async def handle_invoice_payment_failed(invoice_data: dict[str, Any]):
    """Handle failed payment - suspend tenant after grace period."""
    customer_id = invoice_data.get("customer")
    attempt_count = invoice_data.get("attempt_count")

    tenant = await query_one(
        "SELECT id FROM tenants WHERE stripe_customer_id = $1", customer_id
    )

    if tenant:
        # Suspend after 3 failed attempts
        if attempt_count >= 3:
            await execute(
                """
                UPDATE tenants
                SET status = 'suspended',
                    metadata = metadata || jsonb_build_object('suspend_reason', 'payment_failed'),
                    updated_at = now()
                WHERE id = $1
                """,
                tenant["id"],
            )

        await execute(
            """
            INSERT INTO billing_events (tenant_id, event_type, event_data)
            VALUES ($1, 'payment.failed', $2)
            """,
            tenant["id"],
            invoice_data,
        )

    return {"status": "payment_failed_recorded"}


async def process_webhook(event_type: str, data: dict[str, Any]) -> dict[str, Any]:
    """Process Stripe webhook event."""
    handlers = {
        "checkout.session.completed": handle_checkout_completed,
        "customer.subscription.updated": handle_subscription_updated,
        "customer.subscription.deleted": handle_subscription_deleted,
        "invoice.payment_succeeded": handle_invoice_payment_succeeded,
        "invoice.payment_failed": handle_invoice_payment_failed,
    }

    handler = handlers.get(event_type)
    if handler:
        return await handler(data)

    return {"status": "unhandled_event", "type": event_type}


async def get_tenant_usage(tenant_id: str) -> dict[str, Any]:
    """Get current usage stats for tenant."""
    tenant = await query_one(
        "SELECT plan, limits, usage FROM tenants WHERE id = $1", tenant_id
    )

    if not tenant:
        raise ValueError(f"Tenant not found: {tenant_id}")

    limits = tenant["limits"]
    usage = tenant["usage"]

    return {
        "plan": tenant["plan"],
        "limits": limits,
        "usage": usage,
        "percentages": {
            "sessions": (
                (usage.get("sessions", 0) / limits["sessions_per_month"] * 100)
                if limits["sessions_per_month"] > 0
                else 0
            ),
            "memory_items": (
                (usage.get("memory_items", 0) / limits["memory_items"] * 100)
                if limits["memory_items"] > 0
                else 0
            ),
            "document_mb": (
                (usage.get("document_mb", 0) / limits["document_mb"] * 100)
                if limits["document_mb"] > 0
                else 0
            ),
            "llm_tokens": (
                (usage.get("llm_tokens", 0) / limits["llm_tokens_per_month"] * 100)
                if limits["llm_tokens_per_month"] > 0
                else 0
            ),
        },
    }
