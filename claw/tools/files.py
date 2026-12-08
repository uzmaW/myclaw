from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Any

from .base import PRIVILEGED, ToolContext, ToolResult, tool

TEXT_SUFFIXES = {
    ".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".py", ".js", ".ts", ".tsx",
    ".html", ".css", ".sql", ".yaml", ".yml", ".toml", ".ini", ".log", ".xml",
    ".r", ".sh", ".java", ".go", ".rs", ".c", ".h", ".cpp", ".env", ".gitignore",
}


def _dir_entry(path: Path) -> dict[str, Any]:
    try:
        stat = path.stat()
        return {
            "name": path.name + ("/" if path.is_dir() else ""),
            "kind": "dir" if path.is_dir() else "file",
            "size": stat.st_size,
        }
    except OSError:
        return {"name": path.name, "kind": "unknown", "size": 0}


@tool(
    name="list_files",
    description=(
        "List files and folders inside the Claw workspace (uploads, outputs). "
        "Use this first to discover what documents the user has provided."
    ),
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Relative directory path, default is the workspace root."},
            "glob": {"type": "string", "description": "Optional filename filter, e.g. '*.csv'."},
        },
        "required": [],
    },
    category="Files",
)
def list_files(ctx: ToolContext, path: str = ".", glob: str | None = None) -> ToolResult:
    target = ctx.resolve(path)
    if not target.exists():
        return ToolResult(f"No such directory: {path}", ok=False)
    if target.is_file():
        return ToolResult(str(_dir_entry(target)))
    entries = sorted(target.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    if glob:
        entries = [p for p in entries if p.match(glob)]
        if not entries:
            elsewhere = [
                str(p.relative_to(ctx.workspace))
                for p in ctx.workspace.rglob("*")
                if p.is_file() and p.match(glob)
            ][:10]
            if elsewhere:
                return ToolResult(
                    f"No match for glob '{glob}' in {path} — found instead: {', '.join(elsewhere)}"
                )
            return ToolResult(f"No match for glob '{glob}' in {path}")
    if not entries:
        return ToolResult(f"(empty) in {path} — relative workspace paths only")
    lines = []
    for p in entries[:300]:
        e = _dir_entry(p)
        size = "" if e["kind"] == "dir" else f"  {e['size']:,} B"
        lines.append(f"{e['name']:<60}{size}")
    return ToolResult("\n".join(lines), data={"count": len(entries)})


@tool(
    name="read_file",
    description=(
        "Read a text file from the workspace (csv, md, json, source code, logs). "
        "Returns numbered lines. Use offset/limit to page through large files. "
        "For PDFs use read_pdf; for tabular analysis use profile_csv / query_data."
    ),
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Relative or absolute file path."},
            "offset": {"type": "integer", "description": "1-based first line to read.", "default": 1},
            "limit": {"type": "integer", "description": "Maximum number of lines.", "default": 200},
        },
        "required": ["path"],
    },
    category="Files",
)
def read_file(ctx: ToolContext, path: str, offset: int = 1, limit: int = 200) -> ToolResult:
    target = ctx.resolve(path)
    if not target.exists():
        return ToolResult(f"No such file: {path}", ok=False)
    if target.is_dir():
        return ToolResult(f"{path} is a directory. Use list_files instead.", ok=False)
    suffix = target.suffix.lower()
    if suffix not in TEXT_SUFFIXES and suffix != "":
        mime, _ = mimetypes.guess_type(target.name)
        if not (mime and mime.startswith("text/")):
            return ToolResult(
                f"{path} looks binary ({mime or suffix}). Use the dedicated tool for this format "
                "(read_pdf for PDFs, profile_csv for spreadsheets).",
                ok=False,
            )
    raw = target.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    lines = text.splitlines()
    start = max(offset - 1, 0)
    window = lines[start : start + max(limit, 1)]
    numbered = [f"{start + i + 1:>6}| {line}" for i, line in enumerate(window)]
    header = f"{path} — lines {start + 1}-{start + len(window)} of {len(lines)}"
    body = "\n".join(numbered) if numbered else "(no lines in range)"
    return ToolResult(f"{header}\n{body}", data={"total_lines": len(lines)})


@tool(
    name="write_file",
    description=(
        "Write a text file inside the workspace (reports, cleaned CSV, scripts, summaries). "
        "Overwrites existing files. Never use it to touch paths outside the workspace."
    ),
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Relative path inside the workspace."},
            "content": {"type": "string", "description": "Full file content to write."},
        },
        "required": ["path", "content"],
    },
    category="Files",
)
def write_file(ctx: ToolContext, path: str, content: str) -> ToolResult:
    target = ctx.resolve(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    rel = target.relative_to(ctx.settings.workspace.resolve())
    return ToolResult(f"Wrote {len(content):,} characters to {rel}", data={"path": str(rel)})


@tool(
    name="delete_file",
    description="Delete a file inside the workspace. Requires user approval.",
    parameters={
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    },
    risk=PRIVILEGED,
    category="Files",
)
def delete_file(ctx: ToolContext, path: str) -> ToolResult:
    target = ctx.resolve(path)
    if not target.exists():
        return ToolResult(f"No such file: {path}", ok=False)
    if target.is_dir():
        return ToolResult("Refusing to delete a directory; only files can be deleted.", ok=False)
    target.unlink()
    return ToolResult(f"Deleted {path}")
