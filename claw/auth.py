"""Authentication and authorization for CLAW multi-tenant SaaS."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from typing import Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel, EmailStr

from .config import settings
from .db import execute, fetchval, query_one

# Password hashing
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# JWT configuration
SECRET_KEY = settings.secret_key or secrets.token_urlsafe(32)
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 24 * 60  # 24 hours
REFRESH_TOKEN_EXPIRE_DAYS = 30

# Security scheme
bearer_scheme = HTTPBearer(auto_error=False)


class User(BaseModel):
    """Authenticated user."""

    id: int
    tenant_id: str
    email: str
    name: str | None
    role: str
    status: str


class TokenData(BaseModel):
    """JWT token claims."""

    sub: str  # user_id
    tenant_id: str
    role: str
    exp: int


def hash_password(password: str) -> str:
    """Hash a password using bcrypt."""
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its hash."""
    return pwd_context.verify(plain_password, hashed_password)


def create_access_token(data: dict[str, Any], expires_delta: timedelta | None = None) -> str:
    """Create a JWT access token."""
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)

    to_encode.update({"exp": expire, "iat": datetime.utcnow()})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def decode_access_token(token: str) -> TokenData:
    """Decode and validate a JWT token."""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: str = payload.get("sub")
        tenant_id: str = payload.get("tenant_id")
        role: str = payload.get("role")
        exp: int = payload.get("exp")

        if user_id is None or tenant_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authentication credentials",
            )

        return TokenData(sub=user_id, tenant_id=tenant_id, role=role, exp=exp)
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
        )


async def get_user_by_email(email: str) -> dict[str, Any] | None:
    """Get user by email."""
    return await query_one(
        """
        SELECT u.*, t.name as tenant_name, t.status as tenant_status
        FROM users u
        JOIN tenants t ON t.id = u.tenant_id
        WHERE u.email = $1
        """,
        email,
    )


async def get_user_by_id(user_id: int) -> dict[str, Any] | None:
    """Get user by ID."""
    return await query_one(
        """
        SELECT u.*, t.name as tenant_name, t.status as tenant_status
        FROM users u
        JOIN tenants t ON t.id = u.tenant_id
        WHERE u.id = $1
        """,
        user_id,
    )


async def authenticate_user(email: str, password: str) -> dict[str, Any] | None:
    """Authenticate user with email and password."""
    user = await get_user_by_email(email)
    if not user:
        return None
    if not verify_password(password, user["password_hash"]):
        return None
    if user["status"] != "active":
        return None
    if user["tenant_status"] not in ("active", "trial"):
        return None

    # Update last login
    await execute(
        """
        UPDATE users
        SET last_login_at = now(), updated_at = now()
        WHERE id = $1
        """,
        user["id"],
    )

    return user


async def get_current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)) -> User:
    """Get currently authenticated user from JWT token."""
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token_data = decode_access_token(credentials.credentials)

    user = await get_user_by_id(int(token_data.sub))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )

    if user["status"] != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is not active",
        )

    if user["tenant_status"] not in ("active", "trial"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant account is not active",
        )

    return User(
        id=user["id"],
        tenant_id=user["tenant_id"],
        email=user["email"],
        name=user["name"],
        role=user["role"],
        status=user["status"],
    )


async def get_current_active_user(current_user: User = Depends(get_current_user)) -> User:
    """Get current user, ensuring they are active."""
    if current_user.status != "active":
        raise HTTPException(status_code=400, detail="Inactive user")
    return current_user


async def require_role(*allowed_roles: str):
    """Dependency to require specific roles."""

    async def check_role(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Required role: {', '.join(allowed_roles)}",
            )
        return current_user

    return check_role


async def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Require admin or owner role."""
    if current_user.role not in ("admin", "owner"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return current_user


async def require_owner(current_user: User = Depends(get_current_user)) -> User:
    """Require owner role."""
    if current_user.role != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Owner access required",
        )
    return current_user


def generate_api_key() -> tuple[str, str]:
    """Generate an API key and return (full_key, key_hash)."""
    # Generate key: clawkey_<32 random bytes as hex>
    random_part = secrets.token_hex(32)
    full_key = f"clawkey_{random_part}"

    # Hash for storage
    key_hash = hash_password(full_key)

    return full_key, key_hash


async def verify_api_key(api_key: str) -> dict[str, Any] | None:
    """Verify an API key and return associated tenant/user info."""
    if not api_key.startswith("clawkey_"):
        return None

    # Get key prefix for lookup
    prefix = api_key[:16]  # 'clawkey_' + first 8 chars

    # Find matching key
    key_record = await query_one(
        """
        SELECT k.*, t.status as tenant_status
        FROM api_keys k
        JOIN tenants t ON t.id = k.tenant_id
        WHERE k.key_prefix = $1
          AND NOT k.revoked
          AND (k.expires_at IS NULL OR k.expires_at > now())
        """,
        prefix,
    )

    if not key_record:
        return None

    # Verify full key hash
    if not verify_password(api_key, key_record["key_hash"]):
        return None

    # Check tenant status
    if key_record["tenant_status"] not in ("active", "trial"):
        return None

    # Update last used
    await execute(
        """
        UPDATE api_keys
        SET last_used_at = now()
        WHERE id = $1
        """,
        key_record["id"],
    )

    return key_record


async def get_current_user_or_api_key(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> tuple[User | None, dict[str, Any] | None]:
    """Get current user from JWT or API key. Returns (user, api_key) tuple."""
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication credentials",
        )

    token = credentials.credentials

    # Try JWT first
    if not token.startswith("clawkey_"):
        try:
            user = await get_current_user(credentials)
            return user, None
        except HTTPException:
            pass

    # Try API key
    api_key_record = await verify_api_key(token)
    if api_key_record:
        return None, api_key_record

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid authentication credentials",
    )


async def log_audit_event(
    tenant_id: str,
    event_type: str,
    event_data: dict[str, Any] | None = None,
    user_id: int | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
):
    """Log an audit event."""
    await execute(
        """
        INSERT INTO audit_log (tenant_id, user_id, event_type, event_data, ip_address, user_agent)
        VALUES ($1, $2, $3, $4, $5, $6)
        """,
        tenant_id,
        user_id,
        event_type,
        event_data or {},
        ip_address,
        user_agent,
    )
