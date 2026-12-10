from __future__ import annotations

import re

from ..llm import LLMClient
from .base import ToolContext, ToolResult, tool


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


@tool(
    name="remember",
    description=(
        "Store a durable fact about the user, their project or their preferences in long-term memory. "
        "Save things that will matter in future sessions: goals, constraints, recurring entities, "
        "decisions. One fact per call, written as a standalone sentence."
    ),
    parameters={
        "type": "object",
        "properties": {
            "content": {"type": "string", "description": "The fact to remember, self-contained."},
            "kind": {
                "type": "string",
                "enum": ["fact", "preference", "project", "entity", "decision"],
                "default": "fact",
            },
            "source": {"type": "string", "description": "Optional origin, e.g. 'session' or a filename."},
        },
        "required": ["content"],
    },
    category="Memory",
)
async def remember(
    ctx: ToolContext, content: str, kind: str = "fact", source: str = "session"
) -> ToolResult:
    from ..db import execute, query

    text = _clean(content)
    if not text:
        return ToolResult("Nothing to remember.", ok=False)
    if kind not in {"fact", "preference", "project", "entity", "decision"}:
        kind = "fact"
    existing = query(
        "SELECT id FROM memories WHERE lower(content) = lower(%s)", (text,)
    )
    if existing:
        return ToolResult(f"Already remembered (memory #{existing[0]['id']}).")
    embedder = LLMClient()
    vector = await embedder.embed_one(text)
    execute(
        "INSERT INTO memories (kind, content, embedding, source) VALUES (%s, %s, %s::vector, %s)",
        (kind, text, vector, source),
    )
    return ToolResult(f"Remembered ({kind}): {text}")


@tool(
    name="recall_memory",
    description=(
        "Search long-term memory by meaning (semantic search over past facts, preferences and projects). "
        "Memory is also injected automatically when relevant — call this to dig deeper."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "top_k": {"type": "integer", "default": 5},
            "kind": {"type": "string", "description": "Optional filter: fact, preference, project, entity, decision."},
        },
        "required": ["query"],
    },
    category="Memory",
)
async def recall_memory(
    ctx: ToolContext, query: str, top_k: int = 5, kind: str | None = None
) -> ToolResult:
    from ..db import query as run

    embedder = LLMClient()
    vector = await embedder.embed_one(query)
    kind_clause = "AND kind = %s" if kind else ""
    rows = run(
        f"""
        SELECT id, kind, content, source,
               1 - (embedding <=> %s::vector) AS score
        FROM memories
        WHERE embedding IS NOT NULL {kind_clause}
        ORDER BY embedding <=> %s::vector
        LIMIT %s
        """,
        [vector] + ([kind] if kind else []) + [vector, min(top_k, 20)],
    )
    if not rows:
        return ToolResult("No matching memories.")
    lines = [
        f"#{r['id']} [{r['kind']}] (score {float(r['score']):.2f}) {r['content']}" for r in rows
    ]
    return ToolResult("\n".join(lines), data={"count": len(rows)})


@tool(
    name="forget_memory",
    description="Delete a memory by its id (shown as #id in recall_memory).",
    parameters={
        "type": "object",
        "properties": {"memory_id": {"type": "integer"}},
        "required": ["memory_id"],
    },
    category="Memory",
)
def forget_memory(ctx: ToolContext, memory_id: int) -> ToolResult:
    from ..db import execute

    n = execute("DELETE FROM memories WHERE id = %s", (memory_id,))
    return ToolResult(f"Deleted memory #{memory_id}" if n else f"No memory #{memory_id}", ok=bool(n))
