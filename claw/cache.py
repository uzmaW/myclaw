"""Redis caching for CLAW multi-tenant SaaS.

Caches:
- User data (reduce DB queries)
- Embeddings (reduce computation)
- Session data
- Tenant data
"""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any

try:
    import redis.asyncio as redis
    REDIS_AVAILABLE = True
except ImportError:
    REDIS_AVAILABLE = False


class Cache:
    """Redis cache wrapper with fallback to no-op."""

    def __init__(self, redis_url: str | None = None):
        self.redis_url = redis_url or os.getenv("REDIS_URL")
        self._client = None

    async def _get_client(self):
        """Lazy initialize Redis client."""
        if self._client is not None:
            return self._client

        if not REDIS_AVAILABLE or not self.redis_url:
            # No Redis available, return None (no-op mode)
            return None

        try:
            self._client = await redis.from_url(
                self.redis_url,
                encoding="utf-8",
                decode_responses=True,
            )
            # Test connection
            await self._client.ping()
            return self._client
        except Exception:
            # Redis unavailable, fall back to no-op
            self._client = False
            return None

    async def get(self, key: str) -> Any | None:
        """Get value from cache."""
        client = await self._get_client()
        if client is None:
            return None

        try:
            value = await client.get(key)
            if value:
                return json.loads(value)
        except Exception:
            pass

        return None

    async def set(self, key: str, value: Any, ttl: int = 300) -> bool:
        """Set value in cache with TTL (seconds)."""
        client = await self._get_client()
        if client is None:
            return False

        try:
            await client.setex(key, ttl, json.dumps(value))
            return True
        except Exception:
            return False

    async def delete(self, key: str) -> bool:
        """Delete value from cache."""
        client = await self._get_client()
        if client is None:
            return False

        try:
            await client.delete(key)
            return True
        except Exception:
            return False

    async def exists(self, key: str) -> bool:
        """Check if key exists in cache."""
        client = await self._get_client()
        if client is None:
            return False

        try:
            return await client.exists(key) > 0
        except Exception:
            return False


# Global cache instance
_cache: Cache | None = None


def get_cache() -> Cache:
    """Get the global cache instance."""
    global _cache
    if _cache is None:
        _cache = Cache()
    return _cache


# Convenience functions with prefixed keys
async def cache_user(user_id: int, user_data: dict, ttl: int = 300):
    """Cache user data for 5 minutes."""
    cache = get_cache()
    await cache.set(f"user:{user_id}", user_data, ttl)


async def get_cached_user(user_id: int) -> dict | None:
    """Get cached user data."""
    cache = get_cache()
    return await cache.get(f"user:{user_id}")


async def cache_tenant(tenant_id: str, tenant_data: dict, ttl: int = 300):
    """Cache tenant data for 5 minutes."""
    cache = get_cache()
    await cache.set(f"tenant:{tenant_id}", tenant_data, ttl)


async def get_cached_tenant(tenant_id: str) -> dict | None:
    """Get cached tenant data."""
    cache = get_cache()
    return await cache.get(f"tenant:{tenant_id}")


async def cache_embedding(text: str, embedding: list[float], ttl: int = 7 * 24 * 3600):
    """Cache embedding for 7 days."""
    cache = get_cache()
    # Use hash of text as key
    text_hash = hashlib.sha256(text.encode()).hexdigest()
    await cache.set(f"embedding:{text_hash}", embedding, ttl)


async def get_cached_embedding(text: str) -> list[float] | None:
    """Get cached embedding."""
    cache = get_cache()
    text_hash = hashlib.sha256(text.encode()).hexdigest()
    return await cache.get(f"embedding:{text_hash}")


async def invalidate_user(user_id: int):
    """Invalidate user cache."""
    cache = get_cache()
    await cache.delete(f"user:{user_id}")


async def invalidate_tenant(tenant_id: str):
    """Invalidate tenant cache."""
    cache = get_cache()
    await cache.delete(f"tenant:{tenant_id}")
