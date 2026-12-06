"""Authentication HTTP routes for CLAW multi-tenant SaaS."""

from __future__ import annotations

import secrets
import uuid
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field

from ..auth import (
    User,
    authenticate_user,
    create_access_token,
    get_current_user,
    hash_password,
    log_audit_event,
)
from ..db import execute, fetchval, query_one

router = APIRouter(prefix="/auth", tags=["auth"])


# Request/Response models
class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=100)
    name: str | None = None
    company_name: str = Field(..., min_length=2, max_length=100)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict[str, Any]
    tenant: dict[str, Any]


class UserResponse(BaseModel):
    id: int
    email: str
    name: str | None
    role: str
    tenant_id: str
    tenant_name: str


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str
    new_password: str = Field(..., min_length=8, max_length=100)


def generate_tenant_slug(company_name: str) -> str:
    """Generate a URL-safe slug from company name."""
    slug = company_name.lower()
    # Replace spaces and special chars with hyphens
    slug = "".join(c if c.isalnum() else "-" for c in slug)
    # Remove consecutive hyphens
    while "--" in slug:
        slug = slug.replace("--", "-")
    # Trim hyphens from ends
    slug = slug.strip("-")
    # Add random suffix to ensure uniqueness
    slug = f"{slug}-{secrets.token_hex(4)}"
    return slug


@router.post("/signup", response_model=TokenResponse)
async def signup(request: Request, data: SignupRequest):
    """Register a new tenant and owner user."""
    # Check if email already exists
    existing = await query_one("SELECT id FROM users WHERE email = $1", data.email)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )

    # Generate tenant ID and slug
    tenant_id = str(uuid.uuid4())
    tenant_slug = generate_tenant_slug(data.company_name)

    # Check slug uniqueness (should be guaranteed by random suffix, but check anyway)
    existing_tenant = await query_one("SELECT id FROM tenants WHERE slug = $1", tenant_slug)
    if existing_tenant:
        tenant_slug = f"{tenant_slug}-{secrets.token_hex(2)}"

    try:
        # Create tenant
        await execute(
            """
            INSERT INTO tenants (id, name, slug, plan, status)
            VALUES ($1, $2, $3, 'free', 'trial')
            """,
            tenant_id,
            data.company_name,
            tenant_slug,
        )

        # Create owner user
        password_hash = hash_password(data.password)
        user_id = await fetchval(
            """
            INSERT INTO users (tenant_id, email, password_hash, name, role, status)
            VALUES ($1, $2, $3, $4, 'owner', 'active')
            RETURNING id
            """,
            tenant_id,
            data.email,
            password_hash,
            data.name or data.email.split("@")[0],
        )

        # Log audit event
        await log_audit_event(
            tenant_id=tenant_id,
            event_type="tenant.created",
            event_data={
                "tenant_name": data.company_name,
                "owner_email": data.email,
            },
            user_id=user_id,
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )

        # Generate JWT token
        access_token = create_access_token(
            data={
                "sub": str(user_id),
                "tenant_id": tenant_id,
                "role": "owner",
            }
        )

        return TokenResponse(
            access_token=access_token,
            user={
                "id": user_id,
                "email": data.email,
                "name": data.name or data.email.split("@")[0],
                "role": "owner",
                "tenant_id": tenant_id,
            },
            tenant={
                "id": tenant_id,
                "name": data.company_name,
                "slug": tenant_slug,
                "plan": "free",
                "status": "trial",
            },
        )

    except Exception as e:
        # Rollback tenant if user creation fails
        await execute("DELETE FROM tenants WHERE id = $1", tenant_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Registration failed: {str(e)}",
        )


@router.post("/login", response_model=TokenResponse)
async def login(request: Request, data: LoginRequest):
    """Authenticate user and return JWT token."""
    user = await authenticate_user(data.email, data.password)

    if not user:
        # Log failed attempt
        await log_audit_event(
            tenant_id="system",
            event_type="auth.login_failed",
            event_data={"email": data.email},
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )

    # Log successful login
    await log_audit_event(
        tenant_id=user["tenant_id"],
        event_type="auth.login_success",
        event_data={"email": data.email},
        user_id=user["id"],
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )

    # Generate JWT token
    access_token = create_access_token(
        data={
            "sub": str(user["id"]),
            "tenant_id": user["tenant_id"],
            "role": user["role"],
        }
    )

    return TokenResponse(
        access_token=access_token,
        user={
            "id": user["id"],
            "email": user["email"],
            "name": user["name"],
            "role": user["role"],
            "tenant_id": user["tenant_id"],
        },
        tenant={
            "id": user["tenant_id"],
            "name": user["tenant_name"],
            "plan": await fetchval(
                "SELECT plan FROM tenants WHERE id = $1", user["tenant_id"]
            ),
            "status": user["tenant_status"],
        },
    )


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)):
    """Get current authenticated user info."""
    tenant = await query_one("SELECT name FROM tenants WHERE id = $1", current_user.tenant_id)

    return UserResponse(
        id=current_user.id,
        email=current_user.email,
        name=current_user.name,
        role=current_user.role,
        tenant_id=current_user.tenant_id,
        tenant_name=tenant["name"] if tenant else "Unknown",
    )


@router.post("/logout")
async def logout(request: Request, current_user: User = Depends(get_current_user)):
    """Logout (client should discard token)."""
    await log_audit_event(
        tenant_id=current_user.tenant_id,
        event_type="auth.logout",
        event_data={"email": current_user.email},
        user_id=current_user.id,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )

    return {"message": "Logged out successfully"}


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(current_user: User = Depends(get_current_user)):
    """Refresh JWT token (extend expiry)."""
    # Get fresh user data
    user = await query_one(
        """
        SELECT u.*, t.name as tenant_name, t.status as tenant_status, t.plan
        FROM users u
        JOIN tenants t ON t.id = u.tenant_id
        WHERE u.id = $1
        """,
        current_user.id,
    )

    if not user or user["status"] != "active":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not active",
        )

    # Generate new token
    access_token = create_access_token(
        data={
            "sub": str(user["id"]),
            "tenant_id": user["tenant_id"],
            "role": user["role"],
        }
    )

    return TokenResponse(
        access_token=access_token,
        user={
            "id": user["id"],
            "email": user["email"],
            "name": user["name"],
            "role": user["role"],
            "tenant_id": user["tenant_id"],
        },
        tenant={
            "id": user["tenant_id"],
            "name": user["tenant_name"],
            "plan": user["plan"],
            "status": user["tenant_status"],
        },
    )


@router.post("/forgot-password")
async def forgot_password(request: Request, data: PasswordResetRequest):
    """Send password reset email (placeholder - implement email sending)."""
    user = await query_one("SELECT id, tenant_id FROM users WHERE email = $1", data.email)

    if not user:
        # Don't reveal if email exists
        return {"message": "If that email exists, a reset link has been sent"}

    # Generate reset token
    reset_token = secrets.token_urlsafe(32)

    # Store token (expires in 1 hour)
    await execute(
        """
        UPDATE users
        SET password_reset_token = $1,
            password_reset_expires_at = now() + interval '1 hour',
            updated_at = now()
        WHERE id = $2
        """,
        reset_token,
        user["id"],
    )

    # Log event
    await log_audit_event(
        tenant_id=user["tenant_id"],
        event_type="auth.password_reset_requested",
        event_data={"email": data.email},
        user_id=user["id"],
        ip_address=request.client.host if request.client else None,
    )

    # TODO: Send email with reset link
    # For now, just return success
    # In production: send email with link like /reset-password?token={reset_token}

    return {"message": "If that email exists, a reset link has been sent"}


@router.post("/reset-password")
async def reset_password(request: Request, data: PasswordResetConfirm):
    """Reset password with token."""
    user = await query_one(
        """
        SELECT id, tenant_id, email
        FROM users
        WHERE password_reset_token = $1
          AND password_reset_expires_at > now()
        """,
        data.token,
    )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired reset token",
        )

    # Update password
    password_hash = hash_password(data.new_password)
    await execute(
        """
        UPDATE users
        SET password_hash = $1,
            password_reset_token = NULL,
            password_reset_expires_at = NULL,
            updated_at = now()
        WHERE id = $2
        """,
        password_hash,
        user["id"],
    )

    # Log event
    await log_audit_event(
        tenant_id=user["tenant_id"],
        event_type="auth.password_reset_completed",
        event_data={"email": user["email"]},
        user_id=user["id"],
        ip_address=request.client.host if request.client else None,
    )

    return {"message": "Password reset successfully"}


@router.post("/verify-email")
async def verify_email(token: str):
    """Verify email with token (placeholder - implement email verification)."""
    user = await query_one(
        """
        SELECT id, tenant_id, email
        FROM users
        WHERE email_verification_token = $1
          AND email_verification_expires_at > now()
        """,
        token,
    )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification token",
        )

    # Mark email as verified
    await execute(
        """
        UPDATE users
        SET email_verified = true,
            email_verification_token = NULL,
            email_verification_expires_at = NULL,
            updated_at = now()
        WHERE id = $1
        """,
        user["id"],
    )

    # Log event
    await log_audit_event(
        tenant_id=user["tenant_id"],
        event_type="auth.email_verified",
        event_data={"email": user["email"]},
        user_id=user["id"],
    )

    return {"message": "Email verified successfully"}
