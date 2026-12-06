"""Authentication middleware for CLAW web application."""

from __future__ import annotations

from typing import Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from ..auth import User, decode_access_token, get_user_by_id
from ..tenancy import tenant_scope


class AuthMiddleware(BaseHTTPMiddleware):
    """
    Middleware to extract JWT token and set tenant context.
    
    For authenticated requests:
    - Extracts JWT from Authorization header
    - Validates token
    - Loads user data
    - Sets tenant_id in request state
    - Activates tenant_scope for database RLS
    """

    # Public endpoints that don't require authentication
    PUBLIC_PATHS = {
        "/",
        "/login.html",
        "/signup.html",
        "/auth/signup",
        "/auth/login",
        "/auth/forgot-password",
        "/auth/reset-password",
        "/auth/verify-email",
        "/api/status",
        "/mcp-app",
    }

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """Process request with authentication."""
        
        # Check if path is public
        if request.url.path in self.PUBLIC_PATHS or request.url.path.startswith("/static/"):
            return await call_next(request)

        # Extract token from Authorization header
        auth_header = request.headers.get("Authorization", "")
        token = None
        
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]  # Remove "Bearer " prefix

        # If no token, check if this is an API endpoint (require auth) or web UI (allow)
        if not token:
            if request.url.path.startswith("/api/") or request.url.path.startswith("/auth/"):
                # API endpoints require auth
                from fastapi import HTTPException, status
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authentication required",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            else:
                # Web UI endpoints - allow but without tenant context
                return await call_next(request)

        # Validate token and get user
        try:
            token_data = decode_access_token(token)
            user = await get_user_by_id(int(token_data.sub))
            
            if not user or user["status"] != "active":
                from fastapi import HTTPException, status
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or inactive user",
                )

            # Set user and tenant in request state
            request.state.user = User(
                id=user["id"],
                tenant_id=user["tenant_id"],
                email=user["email"],
                name=user["name"],
                role=user["role"],
                status=user["status"],
            )
            request.state.tenant_id = user["tenant_id"]

            # Activate tenant scope for database RLS
            with tenant_scope(user["tenant_id"]):
                response = await call_next(request)
                return response

        except Exception as e:
            # Token invalid or expired
            if request.url.path.startswith("/api/"):
                from fastapi import HTTPException, status
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=f"Authentication failed: {str(e)}",
                )
            else:
                # For web UI, let it through (will redirect to login on client side)
                return await call_next(request)


def get_current_user_from_request(request: Request) -> User | None:
    """Get current user from request state (set by middleware)."""
    return getattr(request.state, "user", None)


def get_tenant_id_from_request(request: Request) -> str | None:
    """Get tenant_id from request state (set by middleware)."""
    return getattr(request.state, "tenant_id", None)


def require_auth(request: Request) -> User:
    """
    Dependency to require authentication.
    Use this in endpoints that must have an authenticated user.
    """
    user = get_current_user_from_request(request)
    if not user:
        from fastapi import HTTPException, status
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return user
