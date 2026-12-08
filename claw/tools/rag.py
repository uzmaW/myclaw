from __future__ import annotations

import json
import mimetypes
from pathlib import Path
from typing import Any

from ..config import get_settings
from .base import PRIVILEGED, ToolContext, ToolResult, tool

TEXTUAL = {".md", ".txt", ".rst", ".py", ".js", ".ts", ".java", ".go", ".rs", ".c", ".cpp",
           ".h", ".sql", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".log", ".html", ".css",
           ".sh", ".r", ".json", ".jsonl", ".csv", ".tsv"}
TABULAR = {".csv", ".tsv", ".xlsx", ".xlsm", ".xls", ".parquet", ".json"}
SUPPORTED = TEXTUAL | TABULAR | {".pdf"}


def chunk_text(text: str, size: int | None = None, overlap: int | None = None) -> list[str]:
    s = get_settings()
    size = size or s.chunk_size
    overlap = overlap if overlap is not None else s.chunk_overlap
    clean = "\n".join(line.rstrip() for line in text.splitlines()).strip()
    if not clean:
        return []
    if len(clean) <= size:
        return [clean]
    chunks: list[str] = []
    start = 0
    while start < len(clean):
        end = min(start + size, len(clean))
        if end < len(clean):
            window = clean[start:end]
            cut = max(window.rfind("\n\n"), window.rfind("\n"), window.rfind(". "))
            if cut > size * 0.5:
                end = start + cut + 1
        piece = clean[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(clean):
            break
        start = max(end - overlap, start + 1)
    return chunks


def extract_text(path: Path) -> tuple[str, dict[str, Any]]:
    """Return (text, meta) for any supported file."""
    suffix = path.suffix.lower()
    meta: dict[str, Any] = {"suffix": suffix}

    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        pages = []
        for i, page in enumerate(reader.pages):
            try:
                pages.append(f"[page {i + 1}]\n{(page.extract_text() or '').strip()}")
            except Exception as exc:  # noqa: BLE001
                pages.append(f"[page {i + 1}] extraction error: {exc}")
        meta["pages"] = len(reader.pages)
        return "\n\n".join(pages), meta

    if suffix in TABULAR:
        from .data import load_frame_path

        _, df = load_frame_path(path)
        meta.update({"rows": int(df.shape[0]), "columns": [str(c) for c in df.columns]})
        head = df.head(40).to_csv(index=False)
        lines = [
            f"TABULAR DOCUMENT: {path.name}",
            f"columns: {', '.join(str(c) for c in df.columns)}",
            f"rows: {len(df):,}",
            "",
            "COLUMN PROFILE:",
            df.dtypes.to_string(),
            "",
            "SAMPLE ROWS:",
            head.strip(),
        ]
        numeric = df.select_dtypes(include="number")
        if not numeric.empty:
            lines += ["", "NUMERIC STATISTICS:", numeric.describe().T.to_string()]
        return "\n".join(lines), meta

    if suffix == ".json":
        raw = path.read_text(encoding="utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list) and len(parsed) > 5:
                return f"JSON array with {len(parsed)} items:\n" + json.dumps(
                    parsed[:5], indent=2, ensure_ascii=False
                ), {"items": len(parsed)}
            return json.dumps(parsed, indent=2, ensure_ascii=False), meta
        except json.JSONDecodeError:
            return raw, meta

    raw = path.read_bytes()
    mime, _ = mimetypes.guess_type(path.name)
    if mime and not (mime.startswith("text/") or mime in ("application/json", "application/xml")):
        raise ValueError(f"Unsupported binary type: {mime}")
    return raw.decode("utf-8", errors="replace"), meta


def _supported(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED


@tool(
    name="rag_ingest",
    description=(
        "Add a file (or every supported file in a folder) to the vector knowledge base: "
        "text is extracted, chunked and embedded into Postgres/pgvector so it can be searched later. "
        "Call this for new documents the user drops into the workspace."
    ),
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "File or folder path inside the workspace."},
            "recursive": {"type": "boolean", "default": True, "description": "Recurse into sub-folders."},
        },
        "required": ["path"],
    },
    category="RAG",
)
async def rag_ingest(ctx: ToolContext, path: str, recursive: bool = True) -> ToolResult:
    from ..db import query as run
    from ..db import tx
    from ..llm import LLMClient

    target = ctx.resolve(path)
    if not target.exists():
        return ToolResult(f"No such path: {path}", ok=False)

    if target.is_file():
        files = [target]
    else:
        pattern = "**/*" if recursive else "*"
        files = sorted(p for p in target.glob(pattern) if p.is_file() and _supported(p))

    if not files:
        return ToolResult(f"No supported files found under {path} "
                          f"(supported: {', '.join(sorted(SUPPORTED))})", ok=False)

    embedder = LLMClient()
    settings = get_settings()
    done, skipped, failed = 0, 0, 0
    report: list[str] = []

    for file in files[:60]:
        rel = str(file)
        try:
            existing = run("SELECT id FROM documents WHERE path = %s", (rel,))
            if existing:
                skipped += 1
                report.append(f"= {file.name} (already ingested)")
                continue
            text, meta = extract_text(file)
            pieces = chunk_text(text)
            if not pieces:
                skipped += 1
                report.append(f"! {file.name} (no extractable text)")
                continue
            vectors: list[list[float]] = []
            for i in range(0, len(pieces), settings.embed_batch):
                vectors.extend(await embedder.embed(pieces[i : i + settings.embed_batch]))
            with tx() as conn:
                with conn.execute(
                    "INSERT INTO documents (path, filename, kind, size_bytes, meta) "
                    "VALUES (%s, %s, %s, %s, %s) RETURNING id",
                    (rel, file.name, file.suffix.lower().lstrip("."), file.stat().st_size,
                     json.dumps(meta)),
                ) as cur:
                    doc_id = cur.fetchone()["id"]
                for idx, (piece, vec) in enumerate(zip(pieces, vectors)):
                    conn.execute(
                        "INSERT INTO chunks (document_id, chunk_index, content, embedding) "
                        "VALUES (%s, %s, %s, %s::vector)",
                        (doc_id, idx, piece, vec),
                    )
            done += 1
            report.append(f"+ {file.name} ({len(pieces)} chunks)")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            report.append(f"x {file.name}: {exc}")

    summary = (
        f"Ingested {done} file(s), {skipped} skipped, {failed} failed.\n" + "\n".join(report[:40])
    )
    return ToolResult(summary, data={"ingested": done, "skipped": skipped, "failed": failed})


@tool(
    name="rag_search",
    description=(
        "Semantic search over ingested documents. Returns cited passages with document names, "
        "chunk ids and similarity scores. If nothing passes the similarity threshold, it abstains "
        "instead of returning a misleading nearest match. Cite the returned chunks or say the "
        "knowledge base does not cover the question."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "top_k": {"type": "integer", "default": 6},
            "document": {"type": "string", "description": "Optional filename filter (substring)."},
            "min_score": {
                "type": "number",
                "description": "Minimum cosine similarity (0-1); defaults to CLAW_RAG_MIN_SCORE.",
            },
        },
        "required": ["query"],
    },
    category="RAG",
)
async def rag_search(
    ctx: ToolContext,
    query: str,
    top_k: int = 6,
    document: str | None = None,
    min_score: float | None = None,
) -> ToolResult:
    from ..db import query as run
    from ..llm import LLMClient

    settings = ctx.settings
    threshold = settings.rag_min_score if min_score is None else float(min_score)
    threshold = min(max(threshold, 0.0), 1.0)
    embedder = LLMClient()
    vector = await embedder.embed_one(query)
    k = min(max(top_k, 1), 20)
    doc_clause = "AND d.filename ILIKE %s" if document else ""
    params: list[Any] = [vector]
    if document:
        params.append(f"%{document}%")
    params.extend([vector, k])
    rows = run(
        f"""
        SELECT c.id AS chunk_id, d.path, d.filename, c.chunk_index, c.content,
               1 - (c.embedding <=> %s::vector) AS score
        FROM chunks c
        JOIN documents d ON d.id = c.document_id
        WHERE c.embedding IS NOT NULL {doc_clause}
        ORDER BY c.embedding <=> %s::vector
        LIMIT %s
        """,
        params,
    )

    citations = [
        {
            "document": row["filename"],
            "path": row["path"],
            "chunk_id": row["chunk_id"],
            "chunk_index": row["chunk_index"],
            "score": float(row["score"]),
        }
        for row in rows
        if float(row["score"]) >= threshold
    ]
    best_score = max((float(row["score"]) for row in rows), default=0.0)
    if not citations:
        message = (
            "No retrieved passage is close enough to answer this question. "
            "Say the knowledge base does not cover it rather than guessing. "
            f"best_score={best_score:.3f}, min_score={threshold:.3f}."
        )
        return ToolResult(
            message,
            data={
                "abstained": True,
                "citations": [],
                "count": 0,
                "best_score": best_score,
                "min_score": threshold,
            },
        )

    by_chunk = {row["chunk_id"]: row for row in rows}
    blocks = []
    for citation in citations:
        row = by_chunk[citation["chunk_id"]]
        blocks.append(
            f"[{citation['document']} #{citation['chunk_index']} | "
            f"chunk {citation['chunk_id']} | {citation['score']:.2f}]\n"
            f"{row['content'][:900]}"
        )
    return ToolResult(
        "\n\n---\n\n".join(blocks),
        data={
            "abstained": False,
            "citations": citations,
            "count": len(citations),
            "best_score": best_score,
            "min_score": threshold,
        },
    )


@tool(
    name="rag_documents",
    description="List documents currently in the vector knowledge base with their chunk counts.",
    parameters={"type": "object", "properties": {}, "required": []},
    category="RAG",
)
def rag_documents(ctx: ToolContext) -> ToolResult:
    from ..db import query as run

    rows = run(
        """
        SELECT d.id, d.filename, d.kind, d.size_bytes, d.created_at, count(c.id) AS chunks
        FROM documents d LEFT JOIN chunks c ON c.document_id = d.id
        GROUP BY d.id ORDER BY d.id DESC LIMIT 100
        """
    )
    if not rows:
        return ToolResult("Knowledge base is empty. Use rag_ingest on a file or folder.")
    lines = []
    for r in rows:
        lines.append(f"#{r['id']} {r['filename']} ({r['kind']}, {r['size_bytes']:,} B, {r['chunks']} chunks)")
    return ToolResult("\n".join(lines), data={"count": len(rows)})


@tool(
    name="rag_forget",
    description="Remove a document and all of its chunks from the knowledge base.",
    parameters={"type": "object", "properties": {"document_id": {"type": "integer"}}, "required": ["document_id"]},
    risk=PRIVILEGED,
    category="RAG",
)
def rag_forget(ctx: ToolContext, document_id: int) -> ToolResult:
    from ..db import execute

    n = execute("DELETE FROM documents WHERE id = %s", (document_id,))
    return ToolResult(f"Removed document #{document_id}", ok=bool(n))


def supported_suffixes() -> list[str]:
    return sorted(SUPPORTED)
