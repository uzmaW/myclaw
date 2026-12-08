"""Monitoring and observability for CLAW multi-tenant SaaS.

Integrations:
- Prometheus metrics
- Sentry error tracking
- Health checks
"""

from __future__ import annotations

import os
import time
from typing import Callable

try:
    from prometheus_client import Counter, Histogram, Gauge, generate_latest, CONTENT_TYPE_LATEST
    PROMETHEUS_AVAILABLE = True
except ImportError:
    PROMETHEUS_AVAILABLE = False

try:
    import sentry_sdk
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    SENTRY_AVAILABLE = True
    
    # SQLAlchemy integration is optional
    try:
        from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
        SQLALCHEMY_INTEGRATION_AVAILABLE = True
    except (ImportError, Exception):
        SQLALCHEMY_INTEGRATION_AVAILABLE = False
        SqlalchemyIntegration = None
except ImportError:
    SENTRY_AVAILABLE = False
    SQLALCHEMY_INTEGRATION_AVAILABLE = False
    SqlalchemyIntegration = None


# Prometheus Metrics
if PROMETHEUS_AVAILABLE:
    # Request metrics
    http_requests_total = Counter(
        'http_requests_total',
        'Total HTTP requests',
        ['method', 'endpoint', 'status']
    )
    
    http_request_duration_seconds = Histogram(
        'http_request_duration_seconds',
        'HTTP request duration',
        ['method', 'endpoint']
    )
    
    # Business metrics
    auth_requests_total = Counter(
        'auth_requests_total',
        'Total authentication requests',
        ['action', 'status']
    )
    
    llm_requests_total = Counter(
        'llm_requests_total',
        'Total LLM requests',
        ['provider', 'model', 'status']
    )
    
    llm_tokens_total = Counter(
        'llm_tokens_total',
        'Total LLM tokens consumed',
        ['provider', 'model', 'type']
    )
    
    llm_request_duration_seconds = Histogram(
        'llm_request_duration_seconds',
        'LLM request duration',
        ['provider', 'model']
    )
    
    storage_operations_total = Counter(
        'storage_operations_total',
        'Total storage operations',
        ['operation', 'status']
    )
    
    storage_bytes_total = Counter(
        'storage_bytes_total',
        'Total bytes stored/retrieved',
        ['operation']
    )
    
    # System metrics
    active_sessions = Gauge(
        'active_sessions',
        'Number of active user sessions'
    )
    
    tenant_count = Gauge(
        'tenant_count',
        'Total number of tenants'
    )
    
    cache_hits_total = Counter(
        'cache_hits_total',
        'Total cache hits',
        ['cache_type']
    )
    
    cache_misses_total = Counter(
        'cache_misses_total',
        'Total cache misses',
        ['cache_type']
    )


def init_sentry():
    """Initialize Sentry error tracking."""
    if not SENTRY_AVAILABLE:
        return
    
    sentry_dsn = os.getenv("SENTRY_DSN")
    if not sentry_dsn:
        return
    
    integrations = [FastApiIntegration()]
    if SQLALCHEMY_INTEGRATION_AVAILABLE:
        integrations.append(SqlalchemyIntegration())
    
    sentry_sdk.init(
        dsn=sentry_dsn,
        environment=os.getenv("ENVIRONMENT", "production"),
        integrations=integrations,
        traces_sample_rate=0.1,  # 10% of transactions
        profiles_sample_rate=0.1,  # 10% of transactions
    )


def track_http_request(method: str, endpoint: str, status: int, duration: float):
    """Track HTTP request metrics."""
    if not PROMETHEUS_AVAILABLE:
        return
    
    http_requests_total.labels(method=method, endpoint=endpoint, status=status).inc()
    http_request_duration_seconds.labels(method=method, endpoint=endpoint).observe(duration)


def track_auth_request(action: str, status: str):
    """Track authentication request."""
    if not PROMETHEUS_AVAILABLE:
        return
    
    auth_requests_total.labels(action=action, status=status).inc()


def track_llm_request(
    provider: str,
    model: str,
    status: str,
    duration: float,
    input_tokens: int = 0,
    output_tokens: int = 0,
):
    """Track LLM request metrics."""
    if not PROMETHEUS_AVAILABLE:
        return
    
    llm_requests_total.labels(provider=provider, model=model, status=status).inc()
    llm_request_duration_seconds.labels(provider=provider, model=model).observe(duration)
    
    if input_tokens > 0:
        llm_tokens_total.labels(provider=provider, model=model, type="input").inc(input_tokens)
    if output_tokens > 0:
        llm_tokens_total.labels(provider=provider, model=model, type="output").inc(output_tokens)


def track_storage_operation(operation: str, status: str, bytes_count: int = 0):
    """Track storage operation metrics."""
    if not PROMETHEUS_AVAILABLE:
        return
    
    storage_operations_total.labels(operation=operation, status=status).inc()
    
    if bytes_count > 0:
        storage_bytes_total.labels(operation=operation).inc(bytes_count)


def track_cache_hit(cache_type: str):
    """Track cache hit."""
    if not PROMETHEUS_AVAILABLE:
        return
    
    cache_hits_total.labels(cache_type=cache_type).inc()


def track_cache_miss(cache_type: str):
    """Track cache miss."""
    if not PROMETHEUS_AVAILABLE:
        return
    
    cache_misses_total.labels(cache_type=cache_type).inc()


def update_active_sessions(count: int):
    """Update active sessions gauge."""
    if not PROMETHEUS_AVAILABLE:
        return
    
    active_sessions.set(count)


def update_tenant_count(count: int):
    """Update tenant count gauge."""
    if not PROMETHEUS_AVAILABLE:
        return
    
    tenant_count.set(count)


def get_metrics() -> tuple[str, str]:
    """Get Prometheus metrics output."""
    if not PROMETHEUS_AVAILABLE:
        return "Prometheus not available", "text/plain"
    
    return generate_latest(), CONTENT_TYPE_LATEST


# Health check
class HealthCheck:
    """System health check."""
    
    def __init__(self):
        self.checks: dict[str, Callable] = {}
    
    def register(self, name: str, check_func: Callable):
        """Register a health check."""
        self.checks[name] = check_func
    
    async def run_all(self) -> dict:
        """Run all health checks."""
        results = {}
        overall_status = "healthy"
        
        for name, check_func in self.checks.items():
            try:
                result = await check_func()
                results[name] = {
                    "status": "healthy" if result else "unhealthy",
                    "message": "OK" if result else "Check failed",
                }
                if not result:
                    overall_status = "unhealthy"
            except Exception as e:
                results[name] = {
                    "status": "unhealthy",
                    "message": str(e),
                }
                overall_status = "unhealthy"
        
        return {
            "status": overall_status,
            "checks": results,
            "timestamp": time.time(),
        }


# Global health check instance
_health_check = HealthCheck()


def get_health_check() -> HealthCheck:
    """Get the global health check instance."""
    return _health_check


# Example health checks
async def check_database() -> bool:
    """Check database connectivity."""
    from .db import get_db
    
    try:
        async with get_db() as conn:
            await conn.execute("SELECT 1")
        return True
    except Exception:
        return False


async def check_redis() -> bool:
    """Check Redis connectivity."""
    from .cache import get_cache
    
    try:
        cache = get_cache()
        await cache.set("health_check", "ok", ttl=10)
        result = await cache.get("health_check")
        return result == "ok"
    except Exception:
        return False


async def check_llm() -> bool:
    """Check LLM provider availability."""
    # This is a placeholder - implement based on your LLM setup
    return True


# Register default health checks
_health_check.register("database", check_database)
_health_check.register("redis", check_redis)
_health_check.register("llm", check_llm)
