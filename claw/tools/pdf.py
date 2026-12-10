from __future__ import annotations

from pathlib import Path

from .base import ToolContext, ToolResult, tool


def _open(ctx: ToolContext, path: str):
    from pypdf import PdfReader

    target = ctx.resolve(path)
    if not target.exists():
        raise FileNotFoundError(f"No such file: {path}")
    if target.suffix.lower() != ".pdf":
        raise ValueError(f"read_pdf only accepts .pdf files (got {target.suffix})")
    return target, PdfReader(str(target))


@tool(
    name="list_pdf_pages",
    description="Get a PDF's page count and the opening snippet of each page (a cheap table of contents).",
    parameters={
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    },
    category="PDF",
)
def list_pdf_pages(ctx: ToolContext, path: str) -> ToolResult:
    target, reader = _open(ctx, path)
    lines = [f"{target.name}: {len(reader.pages)} pages"]
    for i, page in enumerate(reader.pages[:80]):
        try:
            text = (page.extract_text() or "").strip().replace("\n", " ")
        except Exception:
            text = ""
        lines.append(f"[p{i + 1}] {text[:160]}")
    return ToolResult("\n".join(lines), data={"pages": len(reader.pages)})


@tool(
    name="read_pdf",
    description=(
        "Extract text from a PDF. Give a 1-based page range (e.g. pages='1-5') or read the whole "
        "document. Returns page-labelled text; long documents are truncated, so prefer page ranges."
    ),
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "pages": {"type": "string", "description": "Page range like '1-5' or '3'. Default: all pages (truncated)."},
            "max_chars": {"type": "integer", "description": "Hard cap on returned characters.", "default": 24000},
        },
        "required": ["path"],
    },
    category="PDF",
)
def read_pdf(ctx: ToolContext, path: str, pages: str | None = None, max_chars: int = 24000) -> ToolResult:
    target, reader = _open(ctx, path)
    total = len(reader.pages)
    if pages:
        start_s, _, end_s = pages.partition("-")
        start = max(int(start_s) - 1, 0)
        end = min(int(end_s or start_s), total)
    else:
        start, end = 0, total

    chunks: list[str] = []
    used = 0
    truncated = False
    for i in range(start, end):
        try:
            text = reader.pages[i].extract_text() or ""
        except Exception as exc:  # noqa: BLE001
            text = f"[page extraction failed: {exc}]"
        block = f"\n===== page {i + 1}/{total} =====\n{text.strip()}"
        if used + len(block) > max_chars:
            truncated = True
            break
        chunks.append(block)
        used += len(block)

    body = "".join(chunks).strip()
    if not body:
        return ToolResult(
            "No selectable text found. This PDF may be scanned images — no OCR tool is installed.",
            ok=False,
        )
    note = "\n[truncated — request a narrower page range]" if truncated else ""
    return ToolResult(body + note, data={"pages_read": len(chunks), "total_pages": total})


@tool(
    name="pdf_tables",
    description="Extract table-like structures from specific PDF pages (best on clean text-based tables).",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "pages": {"type": "string", "description": "1-based page range like '2-4'. Default: first 5 pages."},
        },
        "required": ["path"],
    },
    category="PDF",
)
def pdf_tables(ctx: ToolContext, path: str, pages: str | None = None) -> ToolResult:
    target, reader = _open(ctx, path)
    total = len(reader.pages)
    if pages:
        start_s, _, end_s = pages.partition("-")
        start = max(int(start_s) - 1, 0)
        end = min(int(end_s or start_s), total)
    else:
        start, end = 0, min(total, 5)

    found = 0
    out: list[str] = []
    for i in range(start, end):
        try:
            tables = reader.pages[i].extract_tables() or []
        except Exception as exc:  # noqa: BLE001
            out.append(f"[p{i + 1}] extraction failed: {exc}")
            continue
        for t_index, table in enumerate(tables):
            found += 1
            out.append(f"[p{i + 1} table {t_index + 1}]")
            for row in table:
                cells = [("" if c is None else str(c).replace("\n", " ")) for c in row]
                out.append(" | ".join(cells))
            out.append("")
    if not found:
        return ToolResult(
            f"No tables detected on pages {start + 1}-{end}. Fall back to read_pdf for that range.",
            ok=False,
        )
    return ToolResult("\n".join(out), data={"tables": found})


def pdf_page_count(path: Path) -> int:
    from pypdf import PdfReader

    return len(PdfReader(str(path)).pages)
