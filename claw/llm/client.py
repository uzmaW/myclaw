"""Streaming OpenAI-compatible client for llama.cpp's llama-server.

Handles two tool-calling styles:
  1. native ``tool_calls`` frames from the SSE stream (models with real tool templates)
  2. fenced ```json tool blocks in plain text (smaller models / no tool template)
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

import httpx

from ..config import get_settings

TOOL_BLOCK_RE = re.compile(
    r"```(?:json)?\s*\{.*?\"(?:name|tool)\"\s*:.*?\}\s*```",
    re.DOTALL,
)


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str

    @property
    def args(self) -> dict[str, Any]:
        if not self.arguments.strip():
            return {}
        try:
            parsed = json.loads(self.arguments)
        except json.JSONDecodeError:
            return {}
        if isinstance(parsed, dict) and "arguments" in parsed and "name" in parsed:
            parsed = parsed["arguments"]
        return parsed if isinstance(parsed, dict) else {"input": parsed}


@dataclass
class Completion:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = "stop"
    usage: dict[str, Any] = field(default_factory=dict)


def _parse_tool_block(text: str) -> list[ToolCall]:
    """Fallback: extract ```json {"name": ..., "arguments": {...}}``` blocks."""
    calls: list[ToolCall] = []
    for i, match in enumerate(TOOL_BLOCK_RE.findall(text)):
        raw = match.strip().strip("`")
        raw = re.sub(r"^json\s*", "", raw)
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict):
            continue
        name = payload.get("name") or payload.get("tool") or payload.get("function")
        args = payload.get("arguments") or payload.get("parameters") or payload.get("args") or {}
        if not isinstance(name, str):
            continue
        if isinstance(args, str):
            arg_text = args
        else:
            arg_text = json.dumps(args)
        calls.append(ToolCall(id=f"fb_{i}", name=name, arguments=arg_text))
    return calls


def strip_tool_blocks(text: str) -> str:
    cleaned = TOOL_BLOCK_RE.sub("", text).strip()
    return cleaned or text


class LLMClient:
    def __init__(self, base_url: str | None = None, model: str | None = None, timeout: float | None = None):
        s = get_settings()
        self.base_url = (base_url or s.llm_base_url).rstrip("/")
        self.model = model or s.model
        self.timeout = timeout or s.llm_timeout
        self.temperature = s.temperature
        self.max_tokens = s.max_tokens

    async def health(self) -> bool:
        url = self.base_url.rsplit("/v1", 1)[0] + "/health"
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                r = await client.get(url)
                return r.status_code == 200 and r.json().get("status") == "ok"
        except Exception:
            return False

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        on_token=None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> Completion:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature if temperature is None else temperature,
            "max_tokens": max_tokens or self.max_tokens,
            "stream": True,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        result = Completion()
        async with httpx.AsyncClient(timeout=httpx.Timeout(self.timeout, connect=15)) as client:
            async with client.stream(
                "POST", f"{self.base_url}/chat/completions", json=payload
            ) as resp:
                if resp.status_code != 200:
                    body = (await resp.aread()).decode("utf-8", "replace")
                    raise RuntimeError(f"LLM HTTP {resp.status_code}: {body[:500]}")
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("usage"):
                        result.usage = chunk["usage"]
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("finish_reason"):
                            result.finish_reason = delta["finish_reason"]
                        piece = delta.get("content")
                        if piece:
                            result.content += piece
                            if on_token:
                                await _maybe_await(on_token(piece))
                        for tc in delta.get("tool_calls") or []:
                            idx = tc.get("index", 0)
                            while len(result.tool_calls) <= idx:
                                result.tool_calls.append(ToolCall(id="", name="", arguments=""))
                            slot = result.tool_calls[idx]
                            if tc.get("id"):
                                slot.id = tc["id"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                slot.name = fn["name"]
                            if fn.get("arguments"):
                                slot.arguments += fn["arguments"]

        if not result.tool_calls and result.content:
            fallback = _parse_tool_block(result.content)
            if fallback:
                result.tool_calls = fallback
                result.content = strip_tool_blocks(result.content)
                result.finish_reason = "tool_calls"
        result.tool_calls = [t for t in result.tool_calls if t.name]
        return result

    async def embed(self, texts: str | list[str]) -> list[list[float]]:
        settings = get_settings()
        if isinstance(texts, str):
            texts = [texts]
        # keep every input under the embedding model's 512-token window
        texts = [(t or "")[: settings.embed_max_chars] for t in texts]
        url = settings.embed_base_url.rstrip("/") + "/embeddings"
        payload = {"model": "embed", "input": texts}
        last: Exception | None = None
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=get_settings().embed_timeout) as client:
                    r = await client.post(url, json=payload)
                    if r.status_code >= 500:
                        raise RuntimeError(f"embed HTTP {r.status_code}: {r.text[:200]}")
                    r.raise_for_status()
                    data = r.json()["data"]
                    data.sort(key=lambda d: d.get("index", 0))
                    return [d["embedding"] for d in data]
            except Exception as exc:  # noqa: BLE001
                last = exc
                await asyncio.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"embedding failed after retries: {last}")

    async def embed_one(self, text: str) -> list[float]:
        return (await self.embed([text]))[0]


async def _maybe_await(value):
    if hasattr(value, "__await__"):
        return await value
    return value


async def iter_tokens(text: str) -> AsyncIterator[str]:
    for ch in text:
        yield ch
