"""Request-scoped tenant context and tenant-safe storage helpers."""

from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

DEFAULT_TENANT = "default"
_TENANT_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]{0,63}$")
_current_tenant: ContextVar[str] = ContextVar("claw_tenant", default=DEFAULT_TENANT)


def normalize_tenant(value: str | None) -> str:
    tenant = str(value or DEFAULT_TENANT).strip()
    if not _TENANT_RE.fullmatch(tenant):
        raise ValueError("tenant id must be 1-64 letters, digits, '_' or '-'")
    return tenant


def current_tenant() -> str:
    return _current_tenant.get()


@contextmanager
def tenant_scope(tenant_id: str | None) -> Iterator[str]:
    """Set the tenant for one request/tool call, restoring the previous value."""
    tenant = normalize_tenant(tenant_id)
    token = _current_tenant.set(tenant)
    try:
        yield tenant
    finally:
        _current_tenant.reset(token)


def tenant_workspace(root: Path, tenant_id: str | None = None) -> Path:
    tenant = normalize_tenant(tenant_id or current_tenant())
    if tenant == DEFAULT_TENANT:
        return root
    return root / "tenants" / tenant


def tenant_key(tenant_id: str, *parts: object) -> str:
    """Build a collision-resistant key for future KV/cache/queue use."""
    tenant = normalize_tenant(tenant_id)
    suffix = ":".join(str(part) for part in parts)
    return f"tenant:{tenant}:{suffix}" if suffix else f"tenant:{tenant}"


@dataclass(frozen=True)
class TenantEnvelope:
    """Metadata to carry with background work; handlers must re-check it."""

    tenant_id: str
    user_id: str | None = None
    request_id: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "tenant_id", normalize_tenant(self.tenant_id))


__all__ = [
    "DEFAULT_TENANT",
    "TenantEnvelope",
    "current_tenant",
    "normalize_tenant",
    "tenant_key",
    "tenant_scope",
    "tenant_workspace",
]
