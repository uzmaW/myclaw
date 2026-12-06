"""LLM provider abstraction for CLAW multi-tenant SaaS.

Supports multiple LLM providers with per-tenant configuration:
- Local llama.cpp (free tier)
- OpenAI (pro/enterprise or BYOK)
- Cloudflare Workers AI
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from typing import Any

from openai import AsyncOpenAI

from .config import settings
from .usage import track_usage


class LLMProvider(ABC):
    """Abstract base class for LLM providers."""

    @abstractmethod
    async def complete(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> dict:
        """
        Generate a completion.
        
        Returns:
            {
                "content": str,
                "tool_calls": list[dict] | None,
                "usage": {"prompt_tokens": int, "completion_tokens": int, "total_tokens": int}
            }
        """
        pass

    @abstractmethod
    async def health(self) -> bool:
        """Check if provider is healthy."""
        pass


class LocalLLMProvider(LLMProvider):
    """Local llama.cpp provider (for free tier)."""

    def __init__(self, base_url: str | None = None):
        self.base_url = base_url or settings.llm_base_url
        self.client = AsyncOpenAI(base_url=self.base_url, api_key="not-needed")

    async def complete(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> dict:
        """Generate completion using local llama.cpp."""
        response = await self.client.chat.completions.create(
            model=settings.model,
            messages=messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
        )

        choice = response.choices[0]
        return {
            "content": choice.message.content,
            "tool_calls": choice.message.tool_calls if hasattr(choice.message, "tool_calls") else None,
            "usage": {
                "prompt_tokens": response.usage.prompt_tokens,
                "completion_tokens": response.usage.completion_tokens,
                "total_tokens": response.usage.total_tokens,
            },
        }

    async def health(self) -> bool:
        """Check if local LLM is running."""
        try:
            await self.client.models.list()
            return True
        except Exception:
            return False


class OpenAIProvider(LLMProvider):
    """OpenAI provider (for pro/enterprise or BYOK)."""

    def __init__(self, api_key: str | None = None, model: str = "gpt-4o-mini"):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.model = model
        self.client = AsyncOpenAI(api_key=self.api_key)

    async def complete(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> dict:
        """Generate completion using OpenAI."""
        response = await self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
        )

        choice = response.choices[0]
        return {
            "content": choice.message.content,
            "tool_calls": choice.message.tool_calls if hasattr(choice.message, "tool_calls") else None,
            "usage": {
                "prompt_tokens": response.usage.prompt_tokens,
                "completion_tokens": response.usage.completion_tokens,
                "total_tokens": response.usage.total_tokens,
            },
        }

    async def health(self) -> bool:
        """Check if OpenAI is accessible."""
        try:
            await self.client.models.list()
            return True
        except Exception:
            return False


class CloudflareAIProvider(LLMProvider):
    """Cloudflare Workers AI provider (alternative for free/pro tier)."""

    def __init__(self, account_id: str, api_key: str, model: str = "@cf/meta/llama-3-8b-instruct"):
        self.account_id = account_id
        self.api_key = api_key
        self.model = model
        self.base_url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"

    async def complete(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> dict:
        """Generate completion using Cloudflare AI."""
        # Note: Cloudflare AI doesn't support tool calling yet
        import aiohttp

        async with aiohttp.ClientSession() as session:
            async with session.post(
                self.base_url,
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                },
            ) as response:
                data = await response.json()
                
                return {
                    "content": data["result"]["response"],
                    "tool_calls": None,  # Not supported yet
                    "usage": {
                        "prompt_tokens": 0,  # Not provided
                        "completion_tokens": 0,  # Not provided
                        "total_tokens": 0,
                    },
                }

    async def health(self) -> bool:
        """Check if Cloudflare AI is accessible."""
        return True  # Assume always available


async def get_provider_for_tenant(tenant_id: str) -> LLMProvider:
    """
    Get the appropriate LLM provider for a tenant based on their plan and settings.
    
    Strategy:
    - Free tier: Local llama.cpp or Cloudflare AI
    - Pro tier: OpenAI gpt-4o-mini (cost-effective)
    - Enterprise tier: OpenAI gpt-4o (best quality)
    - BYOK: Use tenant's own API key if provided
    """
    from .db import query_one

    tenant = await query_one("SELECT plan, settings FROM tenants WHERE id = $1", tenant_id)

    if not tenant:
        # Default to local
        return LocalLLMProvider()

    # Check if tenant has their own API key (BYOK)
    if tenant["settings"].get("openai_api_key"):
        return OpenAIProvider(
            api_key=tenant["settings"]["openai_api_key"],
            model=tenant["settings"].get("llm_model", "gpt-4o-mini"),
        )

    # Based on plan
    plan = tenant["plan"]
    
    if plan == "free":
        # Use local llama.cpp or Cloudflare AI
        # Prefer local if available, fallback to Cloudflare
        local = LocalLLMProvider()
        if await local.health():
            return local
        
        # Fallback to Cloudflare AI
        cf_account = os.getenv("CLOUDFLARE_ACCOUNT_ID")
        cf_api_key = os.getenv("CLOUDFLARE_API_KEY")
        if cf_account and cf_api_key:
            return CloudflareAIProvider(cf_account, cf_api_key)
        
        # Last resort: use local even if unhealthy
        return local

    elif plan == "pro":
        # Use OpenAI gpt-4o-mini (cost-effective)
        return OpenAIProvider(model="gpt-4o-mini")

    elif plan == "enterprise":
        # Use OpenAI gpt-4o (best quality)
        return OpenAIProvider(model="gpt-4o")

    else:
        # Default to local
        return LocalLLMProvider()


async def complete_with_tracking(
    tenant_id: str,
    messages: list[dict],
    tools: list[dict] | None = None,
    temperature: float = 0.3,
    max_tokens: int = 2048,
) -> dict:
    """
    Generate completion and track token usage.
    
    This is the main function to use in agent code.
    """
    # Get provider
    provider = await get_provider_for_tenant(tenant_id)

    # Generate completion
    result = await provider.complete(messages, tools, temperature, max_tokens)

    # Track usage
    if result["usage"]["total_tokens"] > 0:
        await track_usage(tenant_id, "llm_tokens", result["usage"]["total_tokens"])

    return result
