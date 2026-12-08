"""Claw web service: FastAPI + NDJSON streaming chat, uploads, memory and RAG panels."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ..config import ensure_dirs
from ..core import session as sessions
from ..core.agent import Agent
from ..db import execute, fetchval, query, query_one
from ..llm import LLMClient
from ..mcp_server import mcp_app
from ..mcp_ui import render_app_html
from ..tools.base import ToolContext, get_tools, load_all_tools
from ..tools.rag import rag_ingest, supported_suffixes
from .auth_routes import router as auth_router
from .billing_routes import router as billing_router
from .admin_routes import router as admin_router
from .auth_middleware import AuthMiddleware, require_auth, get_tenant_id_from_request
from ..monitoring import init_sentry, get_metrics, get_health_check

settings = ensure_dirs()
app = FastAPI(title="Claw", version="0.1.0", lifespan=mcp_app.lifespan)
load_all_tools()

# Initialize monitoring
init_sentry()

# Add authentication middleware
app.add_middleware(AuthMiddleware)

# Register routes
app.include_router(auth_router)
app.include_router(billing_router)
app.include_router(admin_router)

STATIC_DIR = Path(__file__).parent / "static"

APPROVALS: dict[str, asyncio.Future] = {}


class ChatRequest(BaseModel):
    message: str
    session_id: int | None = None
    auto_approve: bool = False


class MemoryIn(BaseModel):
    content: str
    kind: str = "fact"


class SessionIn(BaseModel):
    title: str = "New session"


class ApprovalIn(BaseModel):
    approve: bool = True


def _safe_name(name: str) -> str:
    name = Path(name).name
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "file"
    return name[:120]


@app.get("/", response_class=HTMLResponse)
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/mcp-app", response_class=HTMLResponse)
async def mcp_app_preview() -> HTMLResponse:
    """Standalone browser preview of the separate MCP Apps UI layer."""
    return HTMLResponse(render_app_html())


@app.get("/api/status")
async def status() -> dict[str, Any]:
    llm_ok = False
    try:
        llm_ok = await LLMClient().health()
    except Exception:  # noqa: BLE001
        llm_ok = False
    try:
        memories = fetchval("SELECT count(*) FROM memories")
        documents = fetchval("SELECT count(*) FROM documents")
        chunks = fetchval("SELECT count(*) FROM chunks")
        db_ok = True
    except Exception:  # noqa: BLE001
        memories = documents = chunks = 0
        db_ok = False
    embed_ok = False
    try:
        embed_ok = bool(await LLMClient().embed_one("ping"))
    except Exception:  # noqa: BLE001
        embed_ok = False
    return {
        "model": settings.model,
        "llm": llm_ok,
        "embed": embed_ok,
        "database": db_ok,
        "memories": memories,
        "documents": documents,
        "chunks": chunks,
        "workspace": str(settings.workspace),
        "auto_approve_default": settings.auto_approve,
        "supported_types": supported_suffixes(),
        "max_steps": settings.max_steps,
    }


@app.get("/api/sessions")
async def api_sessions() -> list[dict[str, Any]]:
    rows = sessions.list_sessions()
    return [
        {**r, "updated_at": str(r["updated_at"]), "created_at": str(r["created_at"])}
        for r in rows
    ]


@app.post("/api/sessions")
async def api_create_session(body: SessionIn) -> dict[str, Any]:
    sid = sessions.create_session(title=body.title)
    return {"id": sid, "title": body.title}


@app.delete("/api/sessions/{session_id}")
async def api_delete_session(session_id: int) -> dict[str, Any]:
    sessions.delete_session(session_id)
    return {"deleted": session_id}


@app.get("/api/sessions/{session_id}/messages")
async def api_messages(session_id: int) -> list[dict[str, Any]]:
    rows = sessions.get_messages(session_id, limit=500)
    rows.reverse()
    out = []
    for r in rows:
        out.append(
            {
                "id": r["id"],
                "role": r["role"],
                "content": r["content"],
                "tool_calls": sessions.decode_tool_calls(r["tool_calls"]),
                "tool_call_id": r["tool_call_id"],
                "name": r["name"],
                "created_at": str(r["created_at"]),
            }
        )
    return out


@app.post("/api/chat")
async def api_chat(body: ChatRequest, request: Request) -> StreamingResponse:
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def emit(event: dict[str, Any]) -> None:
        await queue.put(event)

    async def approver(approval_id: str, tool: str, args: dict[str, Any]) -> bool:
        """Resolve the approval_request event that ToolContext already emitted."""
        future: asyncio.Future = loop.create_future()
        APPROVALS[approval_id] = future
        try:
            return bool(
                await asyncio.wait_for(future, timeout=settings.approval_timeout)
            )
        except (asyncio.TimeoutError, TimeoutError):
            return False
        finally:
            APPROVALS.pop(approval_id, None)

    ctx = ToolContext(
        settings=settings,
        auto_approve=body.auto_approve,
        on_event=emit,
        approver=approver,
    )
    agent = Agent(ctx=ctx, on_event=emit, auto_approve=body.auto_approve)

    async def runner() -> None:
        try:
            async for _ in agent.run(body.message, session_id=body.session_id):
                pass
        except Exception as exc:  # noqa: BLE001
            await emit({"type": "error", "message": str(exc)})
        finally:
            await emit(None)

    task = asyncio.create_task(runner())

    async def stream():
        try:
            while True:
                event = await queue.get()
                if event is None:
                    break
                yield json.dumps(event, default=str) + "\n"
        finally:
            task.cancel()

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@app.post("/api/approvals/{approval_id}")
async def api_approval(approval_id: str, body: ApprovalIn) -> dict[str, Any]:
    future = APPROVALS.get(approval_id)
    if future is None or future.done():
        raise HTTPException(status_code=404, detail="approval request not found")
    future.set_result(body.approve)
    return {"id": approval_id, "approved": body.approve}


@app.post("/api/upload")
async def api_upload(
    files: list[UploadFile] = File(...), ingest: bool = True
) -> dict[str, Any]:
    ensure_dirs()
    saved: list[dict[str, Any]] = []
    for f in files:
        name = _safe_name(f.filename or "upload")
        dest = settings.uploads_dir / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(await f.read())
        saved.append({"name": name, "path": str(dest), "size": dest.stat().st_size})
    ingested = 0
    if ingest:
        ctx = ToolContext(settings=settings, auto_approve=True)
        for item in saved:
            if Path(item["path"]).suffix.lower() in set(supported_suffixes()):
                res = await rag_ingest(ctx, path=item["path"])
                if res.ok:
                    ingested += 1
    return {"saved": saved, "ingested": ingested}


@app.get("/api/files")
async def api_files() -> list[dict[str, Any]]:
    ensure_dirs()
    out = []
    for path in sorted(settings.workspace.rglob("*")):
        if path.is_dir() or any(p.startswith(".") for p in path.parts):
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        relative = path.relative_to(settings.workspace)
        if relative.parts and relative.parts[0] == "tenants":
            continue
        out.append(
            {
                "path": str(relative),
                "size": size,
                "suffix": path.suffix.lower(),
                "ingested": bool(
                    query_one("SELECT id FROM documents WHERE path = %s", (str(path),))
                ),
            }
        )
    return out[:300]


@app.get("/api/documents")
async def api_documents() -> list[dict[str, Any]]:
    rows = query(
        """
        SELECT d.id, d.filename, d.kind, d.size_bytes, d.status, d.created_at,
               count(c.id) AS chunks
        FROM documents d LEFT JOIN chunks c ON c.document_id = d.id
        GROUP BY d.id ORDER BY d.id DESC LIMIT 200
        """
    )
    return [{**r, "created_at": str(r["created_at"])} for r in rows]


@app.delete("/api/documents/{document_id}")
async def api_delete_document(document_id: int) -> dict[str, Any]:
    execute("DELETE FROM documents WHERE id = %s", (document_id,))
    return {"deleted": document_id}


@app.get("/api/memories")
async def api_memories() -> list[dict[str, Any]]:
    rows = query(
        "SELECT id, kind, content, source, hits, created_at FROM memories ORDER BY id DESC LIMIT 200"
    )
    return [{**r, "created_at": str(r["created_at"])} for r in rows]


@app.post("/api/memories")
async def api_add_memory(body: MemoryIn) -> dict[str, Any]:
    from ..tools.memory_tools import remember

    ctx = ToolContext(settings=settings, auto_approve=True)
    res = await remember(ctx, content=body.content, kind=body.kind, source="web")
    return {"ok": res.ok, "output": res.output}


@app.delete("/api/memories/{memory_id}")
async def api_delete_memory(memory_id: int) -> dict[str, Any]:
    execute("DELETE FROM memories WHERE id = %s", (memory_id,))
    return {"deleted": memory_id}


@app.get("/api/skills")
async def api_skills() -> list[dict[str, Any]]:
    from ..core.skills import load_skills

    return [
        {
            "name": s.name,
            "description": s.description,
            "triggers": s.triggers,
            "always": s.always,
            "category": s.category,
        }
        for s in load_skills()
    ]


@app.get("/api/tools")
async def api_tools() -> list[dict[str, Any]]:
    return [
        {
            "name": t.name,
            "description": t.description,
            "risk": t.risk,
            "category": t.category,
            "parameters": t.parameters,
        }
        for t in get_tools()
    ]


@app.get("/metrics")
async def metrics() -> StreamingResponse:
    """Prometheus metrics endpoint."""
    content, content_type = get_metrics()
    return StreamingResponse(
        iter([content]),
        media_type=content_type,
    )


@app.get("/health")
async def health() -> dict[str, Any]:
    """Health check endpoint for load balancers and monitoring."""
    health_check = get_health_check()
    result = await health_check.run_all()
    
    # Return 503 if unhealthy
    status_code = 200 if result["status"] == "healthy" else 503
    
    from fastapi import Response
    return Response(
        content=json.dumps(result),
        media_type="application/json",
        status_code=status_code,
    )


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/", mcp_app)


def main() -> None:
    import uvicorn

    uvicorn.run(
        "claw.web.app:app",
        host=settings.host,
        port=settings.port,
        log_level="info",
        ws="none",
    )


if __name__ == "__main__":
    main()
