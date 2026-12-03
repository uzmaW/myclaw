"""Long-term memory recall and workspace context assembly."""

from __future__ import annotations

from typing import Any

from ..config import get_settings

NOTABLE_SUFFIXES = {
    ".csv",
    ".tsv",
    ".xlsx",
    ".xls",
    ".parquet",
    ".pdf",
    ".json",
    ".md",
    ".txt",
    ".png",
    ".jpg",
    ".docx",
    ".py",
    ".sql",
    ".zip",
}


async def recall_memories_async(query: str, top_k: int = 4) -> list[dict[str, Any]]:
    from ..db import execute, query as run
    from ..llm import LLMClient

    if not query.strip():
        return []
    try:
        vector = await LLMClient().embed_one(query)
    except Exception:  # noqa: BLE001 - embeddings down must not break chat
        return run(
            "SELECT id, kind, content, source, 0.0::float AS score "
            "FROM memories ORDER BY id DESC LIMIT %s",
            (top_k,),
        )
    rows = run(
        """
        SELECT id, kind, content, source, 1 - (embedding <=> %s::vector) AS score
        FROM memories
        WHERE embedding IS NOT NULL
        ORDER BY embedding <=> %s::vector
        LIMIT %s
        """,
        (vector, vector, min(top_k, 10)),
    )
    if rows:
        # execute(), not query(): an UPDATE produces no result set
        execute(
            "UPDATE memories SET hits = hits + 1, last_used_at = now() WHERE id = ANY(%s)",
            ([r["id"] for r in rows],),
        )
    return rows


def memory_block(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return ""
    return "\n".join(f"- [{r['kind']}] {r['content']}" for r in rows)


def file_inventory(limit: int = 40, workspace=None) -> str:
    """Compact snapshot of the workspace so the model knows what files exist."""
    settings = get_settings()
    root = workspace or settings.workspace
    if not root.exists():
        return "(workspace empty)"
    entries: list[str] = []
    for path in sorted(root.rglob("*")):
        if path.is_dir() or any(part.startswith(".") for part in path.parts):
            continue
        if path.suffix.lower() not in NOTABLE_SUFFIXES and path.suffix != "":
            continue
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        rel = path.relative_to(root)
        if rel.parts and rel.parts[0] == "tenants":
            continue
        entries.append(f"- {rel} ({size:,} B)")
        if len(entries) >= limit:
            break
    if not entries:
        return (
            "(no files yet — ask the user to upload or drop files into the workspace)"
        )
    return "\n".join(entries)


def outputs_listing(limit: int = 10, workspace=None) -> str:
    settings = get_settings()
    out = (workspace / "outputs") if workspace else settings.outputs_dir
    if not out.exists():
        return ""
    files = sorted(out.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    return "\n".join(f"- outputs/{f.name}" for f in files if f.is_file())
