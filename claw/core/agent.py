"""The Claw agent loop: plan → act (tools) → observe, with memory, skills and approvals."""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime
from typing import Any, AsyncIterator, Awaitable, Callable

from ..config import ensure_dirs, get_settings
from ..core import session as sessions
from ..core.memory import (
    file_inventory,
    memory_block,
    outputs_listing,
    recall_memories_async,
)
from ..core.skills import render_skills, select_skills
from ..db import execute
from ..llm import LLMClient, ToolCall
from ..tenancy import tenant_scope
from ..tools.base import ToolContext, call_tool, load_all_tools, tool_schemas

APPROVER = Callable[[str, dict[str, Any]], Awaitable[bool]]

SYSTEM_TEMPLATE = """\
You are Claw — a local-first AI agent running entirely on this machine with a small open model.
You work on the user's files in the workspace and answer using real data, never guesses.

## Operating rules
1. Inspect before you assert. Use list_files / profile_csv / read_pdf / rag_search to ground every claim in actual data.
2. Never do arithmetic in your head — totals, sums and percentages must come out of query_data / run_python.
   Ask for the grand total as an SQL row (e.g. `SELECT sum(x) AS total FROM (…) t`) and quote it verbatim.
   Every number in your answer must come from a tool result produced in THIS turn; earlier messages are
   context, not evidence — re-run the query when asked for a figure, even a follow-up.
3. Prefer purpose-built tools over free-form code: profile_csv and query_data for tables, read_pdf for PDFs,
   rag_search for anything already ingested, run_python only when no tool fits.
4. Workspace paths are relative to {workspace}. New files you create go under outputs/.
5. Reply in markdown. Show concrete numbers, column names and file names. Keep answers tight.
6. When the task is finished, stop calling tools and give the final answer in one message.
7. Only claim outputs a tool actually confirmed (ok=true, path returned). If a tool fails, read the
   error, fix the arguments and retry; after two failures, tell the user it failed. Never invent a file name.
8. Memory: a fact only persists if you call remember(). Replying "Remembered…" as plain text does
   nothing — when the user says remember/note/keep in mind, call the tool before answering. No secrets.
9. Dangerous actions (run_shell, delete_file, rag_forget) need user approval — ask for them only when essential.

## Today
{date}

## Files in workspace
{files}

## Recent outputs
{outputs}

## Long-term memory (recall for this request)
{memories}

## Active skills
{skills}
"""


class Agent:
    def __init__(
        self,
        ctx: ToolContext | None = None,
        llm: LLMClient | None = None,
        approver: APPROVER | None = None,
        on_event: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        auto_approve: bool | None = None,
        system_extra: str = "",
    ):
        ensure_dirs()
        settings = get_settings()
        load_all_tools()
        if ctx is None:
            ctx = ToolContext(
                settings=settings,
                approver=approver,
                on_event=on_event,
                auto_approve=settings.auto_approve
                if auto_approve is None
                else auto_approve,
            )
        else:
            ctx.approver = approver or ctx.approver
            ctx.on_event = on_event or ctx.on_event
            if auto_approve is not None:
                ctx.auto_approve = auto_approve
        self.ctx = ctx
        self.settings = settings
        self.llm = llm or LLMClient()
        self.on_event = on_event
        self.system_extra = (system_extra or "").strip()

    async def _emit(self, event: dict[str, Any]) -> None:
        if self.on_event:
            await self.on_event(event)

    async def _recall(self, text: str) -> list[dict[str, Any]]:
        try:
            return await recall_memories_async(text, top_k=4)
        except Exception as exc:  # noqa: BLE001 - memory failures must not kill the turn
            await self._emit(
                {"type": "diagnostic", "message": f"memory recall failed: {exc}"}
            )
            return []

    def _system_prompt(self, memories_text: str, skills: list) -> str:
        prompt = SYSTEM_TEMPLATE.format(
            workspace=self.ctx.workspace,
            date=datetime.now().strftime("%A, %d %B %Y"),
            files=file_inventory(workspace=self.ctx.workspace),
            outputs=outputs_listing(workspace=self.ctx.workspace) or "(none)",
            memories=memories_text or "(empty)",
            skills=render_skills(skills) or "- (none)",
        )
        if self.system_extra:
            prompt += f"\n\n## Specialist role\n{self.system_extra}\n"
        return prompt

    async def run(
        self,
        user_text: str,
        session_id: int | None = None,
        tools: list[str] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        # Every DB/file operation in the agent inherits the caller's tenant,
        # including sub-agent runs and approval/tool-event writes.
        with tenant_scope(self.ctx.tenant_id):
            self.ctx.ensure_dirs()
            async for event in self._run(user_text, session_id=session_id, tools=tools):
                yield event

    async def _run(
        self,
        user_text: str,
        session_id: int | None = None,
        tools: list[str] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        run_id = uuid.uuid4().hex[:12]
        self.ctx.run_id = run_id

        if session_id is None:
            session_id = sessions.create_session(title=user_text[:80])
        elif sessions.get_session(session_id) is None:
            session_id = sessions.create_session(title=user_text[:80])
        self.ctx.session_id = session_id

        sessions.save_message(session_id, "user", content=user_text)
        sessions.touch_session(
            session_id,
            title=user_text[:80]
            if sessions.get_session(session_id)["title"] == "New session"
            else None,
        )

        memories = await self._recall(user_text)
        mem_text = memory_block(memories)
        skills = select_skills(user_text)
        system = self._system_prompt(mem_text, skills)

        await self._emit(
            {
                "type": "start",
                "session_id": session_id,
                "run_id": run_id,
                "memories": [
                    {
                        "id": m["id"],
                        "content": m["content"],
                        "score": float(m.get("score") or 0),
                    }
                    for m in memories
                ],
                "skills": [s.name for s in skills],
            }
        )

        messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        messages += sessions.history_for(
            session_id, limit=self.settings.history_messages
        )

        schemas = tool_schemas(tools)
        final_text = ""
        for step in range(1, self.settings.max_steps + 1):
            preview: list[str] = []

            async def on_token(piece: str) -> None:
                preview.append(piece)
                await self._emit({"type": "token", "text": piece, "step": step})

            try:
                completion = await self.llm.chat(
                    messages, tools=schemas, on_token=on_token
                )
            except Exception as exc:  # noqa: BLE001
                await self._emit({"type": "error", "message": f"model error: {exc}"})
                yield {
                    "type": "error",
                    "message": f"model error: {exc}",
                    "session_id": session_id,
                }
                return

            assistant_text = completion.content.strip()
            tool_calls = completion.tool_calls

            if not tool_calls:
                sessions.save_message(session_id, "assistant", content=assistant_text)
                final_text = assistant_text
                await self._emit(
                    {
                        "type": "assistant",
                        "text": assistant_text,
                        "step": step,
                        "usage": completion.usage,
                    }
                )
                await self._emit(
                    {
                        "type": "done",
                        "session_id": session_id,
                        "text": assistant_text,
                        "steps": step,
                    }
                )
                yield {
                    "type": "done",
                    "session_id": session_id,
                    "text": assistant_text,
                    "steps": step,
                }
                return

            # model wants to use tools
            await self._emit(
                {
                    "type": "assistant_partial",
                    "text": assistant_text,
                    "tool_calls": [_call_json(t) for t in tool_calls],
                    "step": step,
                }
            )
            sessions.save_message(
                session_id,
                "assistant",
                content=assistant_text or None,
                tool_calls=[_openai_tool_call(t) for t in tool_calls],
            )
            messages.append(
                {
                    "role": "assistant",
                    "content": assistant_text or "",
                    "tool_calls": [_openai_tool_call(t) for t in tool_calls],
                }
            )

            for call in tool_calls:
                args = call.args
                await self._emit(
                    {
                        "type": "tool_start",
                        "tool": call.name,
                        "arguments": _trim(args),
                        "step": step,
                        "run_id": run_id,
                    }
                )
                started = time.perf_counter()
                result = await call_tool(call.name, args, self.ctx)
                duration = int((time.perf_counter() - started) * 1000)
                _log_tool_event(
                    session_id,
                    run_id,
                    call.name,
                    args,
                    result.output,
                    result.ok,
                    duration,
                )

                await self._emit(
                    {
                        "type": "tool_result",
                        "tool": call.name,
                        "ok": result.ok,
                        "output": result.output,
                        "arguments": _trim(args),
                        "duration_ms": duration,
                        "step": step,
                    }
                )
                sessions.save_message(
                    session_id,
                    "tool",
                    content=result.output,
                    tool_call_id=call.id,
                    name=call.name,
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "name": call.name,
                        "content": result.output,
                    }
                )

        note = f"[stopped after {self.settings.max_steps} tool steps — give the user a summary of what was found]"
        messages.append({"role": "user", "content": note})
        try:
            completion = await self.llm.chat(messages, tools=None)
            final_text = completion.content.strip()
        except Exception as exc:  # noqa: BLE001
            final_text = (
                f"(step budget exhausted and the model could not summarize: {exc})"
            )
        sessions.save_message(session_id, "assistant", content=final_text)
        await self._emit(
            {
                "type": "assistant",
                "text": final_text,
                "step": self.settings.max_steps + 1,
            }
        )
        await self._emit(
            {
                "type": "done",
                "session_id": session_id,
                "text": final_text,
                "steps": self.settings.max_steps,
            }
        )
        yield {
            "type": "done",
            "session_id": session_id,
            "text": final_text,
            "steps": self.settings.max_steps,
        }


def _openai_tool_call(call: ToolCall) -> dict[str, Any]:
    return {
        "id": call.id or f"call_{uuid.uuid4().hex[:8]}",
        "type": "function",
        "function": {"name": call.name, "arguments": call.arguments or "{}"},
    }


def _call_json(call: ToolCall) -> dict[str, Any]:
    return {"id": call.id, "name": call.name, "arguments": _trim(call.args)}


def _trim(args: dict[str, Any], limit: int = 500) -> dict[str, Any]:
    out = {}
    for k, v in args.items():
        if isinstance(v, str) and len(v) > limit:
            out[k] = v[:limit] + "…"
        else:
            out[k] = v
    return out


def _log_tool_event(
    session_id: int,
    run_id: str,
    name: str,
    args: dict[str, Any],
    output: str,
    ok: bool,
    duration_ms: int,
) -> None:
    try:
        execute(
            "INSERT INTO tool_events (session_id, run_id, tool, arguments, result, ok, duration_ms) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (
                session_id,
                run_id,
                name,
                json.dumps(_trim(args, 2000), default=str),
                (output or "")[:4000],
                ok,
                duration_ms,
            ),
        )
    except Exception:  # noqa: BLE001 - telemetry must never break the run
        pass
