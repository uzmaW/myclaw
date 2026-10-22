"""Interactive CLI for Claw: chat, ingest, memory, sessions — all local."""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Any

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from .config import ensure_dirs, get_settings
from .core.agent import Agent
from .core import session as sessions
from .tools.base import ToolContext

console = Console()

BANNER = """\
[bold cyan]CLAW[/] — local AI agent  ·  model: [yellow]{model}[/]  ·  workspace: [dim]{ws}[/]
type a question  |  [bold]/help[/] for commands  |  [bold]/quit[/] to exit
"""


def _render_event(event: dict[str, Any], state: dict[str, Any]) -> None:
    kind = event.get("type")
    if kind == "start":
        mems = event.get("memories") or []
        skills = event.get("skills") or []
        bits = []
        if mems:
            bits.append(f"{len(mems)} memories recalled")
        if skills:
            bits.append("skills: " + ", ".join(skills))
        if bits:
            console.print(f"[dim]↻ {' · '.join(bits)}[/]")
    elif kind == "token":
        if not state.get("streaming"):
            state["streaming"] = True
            state["buffer"] = ""
        state["buffer"] += event.get("text", "")
        console.print(event.get("text", ""), end="", markup=False, highlight=False)
    elif kind == "assistant_partial":
        if state.get("streaming"):
            console.print()
            state["streaming"] = False
        calls = event.get("tool_calls") or []
        if calls:
            for c in calls:
                args = ", ".join(f"{k}={str(v)[:40]}" for k, v in (c.get("arguments") or {}).items())
                console.print(f"[bold magenta]◆ {c.get('name')}[/]({args})")
    elif kind == "tool_start":
        state["streaming"] = False
        args = event.get("arguments") or {}
        preview = " ".join(f"{k}={str(v)[:60]}" for k, v in args.items())
        console.print(f"[dim]→ {event.get('tool')}: {preview}[/]")
    elif kind == "tool_result":
        flag = "[green]ok[/]" if event.get("ok") else "[red]fail[/]"
        output = (event.get("output") or "").strip()
        first = output.splitlines()[0] if output else ""
        console.print(
            f"[dim]← {event.get('tool')} {flag} ({event.get('duration_ms', 0)} ms) "
            f"{first[:110]}[/]"
        )
    elif kind == "approval_request":
        console.print(f"[yellow]! approval needed for {event.get('tool')}[/]")
    elif kind == "assistant":
        if state.get("streaming"):
            console.print()
            state["streaming"] = False
        text = (event.get("text") or "").strip()
        if text:
            state["final"] = text
    elif kind == "error":
        console.print(f"[red]error: {event.get('message')}[/]")
    elif kind == "done":
        if state.get("streaming"):
            console.print()
            state["streaming"] = False
        if not state.get("final") and event.get("text"):
            state["final"] = event["text"]


async def _approver(approval_id: str, tool: str, args: dict[str, Any]) -> bool:
    preview = " ".join(f"{k}={str(v)[:80]}" for k, v in list(args.items())[:4])
    console.print(
        Panel(f"[yellow]{tool}[/]  [dim](approval {approval_id})[/]\n{preview}",
              title="approval required", border_style="yellow")
    )
    answer = await asyncio.to_thread(input, "allow? [y/N] ")
    return answer.strip().lower() in {"y", "yes"}


async def chat_loop(session_id: int | None, auto_approve: bool) -> int:
    settings = get_settings()
    ensure_dirs()
    if session_id is None:
        session_id = sessions.create_session()
    console.print(
        Panel(
            Text.from_markup(
                BANNER.format(model=settings.model, ws=settings.workspace)
            ),
            border_style="cyan",
        )
    )
    console.print(f"[dim]session #{session_id} · /sessions to switch · /help for all commands[/]\n")

    while True:
        try:
            user_text = await asyncio.to_thread(input, "[you] ")
        except (EOFError, KeyboardInterrupt):
            console.print("\n[dim]bye[/]")
            return 0
        user_text = user_text.strip()
        if not user_text:
            continue
        if user_text.startswith("/"):
            cmd, _, arg = user_text.partition(" ")
            result = handle_command(cmd.lower(), arg.strip(), session_id, auto_approve)
            if result == "quit":
                console.print("[dim]bye[/]")
                return 0
            if isinstance(result, tuple) and result and result[0] == "approve_toggle":
                auto_approve = bool(result[1])
                console.print(
                    f"[green]auto-approve {'ON' if auto_approve else 'OFF'}[/]"
                )
            elif isinstance(result, int):
                session_id = result
            continue

        state: dict[str, Any] = {}
        events: list[dict[str, Any]] = []

        async def on_event(event: dict[str, Any]) -> None:
            events.append(event)
            _render_event(event, state)

        ctx = ToolContext(settings=settings, auto_approve=auto_approve, approver=None)
        agent = Agent(ctx=ctx, on_event=on_event, auto_approve=auto_approve)
        if not auto_approve:
            ctx.approver = _approver

        try:
            async for _ in agent.run(user_text, session_id=session_id):
                pass
        except KeyboardInterrupt:
            console.print("\n[yellow]interrupted[/]")
            continue
        except Exception as exc:  # noqa: BLE001
            console.print(f"[red]agent error: {exc}[/]")
            continue

        final = state.get("final") or ""
        if final and not state.get("streaming"):
            console.print()
            console.print(Panel(Markdown(final), title="claw", border_style="cyan", title_align="left"))
        console.print()


def handle_command(cmd: str, arg: str, session_id: int, auto_approve: bool):
    from .tools.base import REGISTRY, load_all_tools

    if cmd in {"/quit", "/exit", "/q"}:
        return "quit"
    if cmd == "/help":
        console.print(
            Panel(
                "[bold]/new[/] new session          [bold]/sessions[/] list sessions   "
                "[bold]/use <id>[/] switch session\n"
                "[bold]/docs[/] knowledge base      [bold]/memory[/] long-term memory  "
                "[bold]/skills[/] installed skills\n"
                "[bold]/tools[/] tool registry       [bold]/status[/] services status   "
                "[bold]/remember <fact>[/] store a fact\n"
                "[bold]/ingest <path>[/] add files to RAG   [bold]/approve[/] toggle auto-approve   "
                "[bold]/quit[/] exit",
                title="commands",
                border_style="cyan",
            )
        )
        return session_id
    if cmd == "/new":
        sid = sessions.create_session()
        console.print(f"[green]started session #{sid}[/]")
        return sid
    if cmd == "/sessions":
        rows = sessions.list_sessions()
        table = Table(title="sessions")
        table.add_column("id", style="bold")
        table.add_column("title")
        table.add_column("msgs", justify="right")
        table.add_column("updated")
        for r in rows:
            marker = "←" if r["id"] == session_id else ""
            table.add_row(
                str(r["id"]), f"{r['title'][:40]} {marker}", str(r["messages"]),
                str(r["updated_at"])[:19],
            )
        console.print(table)
        return session_id
    if cmd == "/use":
        try:
            sid = int(arg)
        except ValueError:
            console.print("[red]usage: /use <session_id>[/]")
            return session_id
        if sessions.get_session(sid) is None:
            console.print(f"[red]no session #{sid}[/]")
            return session_id
        console.print(f"[green]switched to session #{sid}[/]")
        return sid
    if cmd == "/docs":
        from .tools.rag import rag_documents

        console.print(Panel(rag_documents(ToolContext(settings=get_settings())).output, title="knowledge base"))
        return session_id
    if cmd == "/memory":
        from .db import query

        rows = query("SELECT id, kind, content, hits, created_at FROM memories ORDER BY id DESC LIMIT 50")
        if not rows:
            console.print("[dim]no memories yet[/]")
            return session_id
        table = Table(title="long-term memory")
        for col in ("id", "kind", "content", "hits"):
            table.add_column(col)
        for r in rows:
            table.add_row(str(r["id"]), r["kind"], r["content"][:80], str(r["hits"]))
        console.print(table)
        return session_id
    if cmd == "/skills":
        from .core.skills import load_skills

        table = Table(title="skills")
        table.add_column("name", style="bold")
        table.add_column("description")
        table.add_column("triggers")
        for s in load_skills():
            table.add_row(s.name, s.description[:70], ", ".join(s.triggers[:6]))
        console.print(table)
        return session_id
    if cmd == "/tools":
        load_all_tools()
        table = Table(title="tools")
        table.add_column("name", style="bold")
        table.add_column("risk")
        table.add_column("description")
        for t in sorted(REGISTRY.values(), key=lambda x: x.name):
            table.add_row(t.name, t.risk, t.description.split(".")[0][:80])
        console.print(table)
        return session_id
    if cmd == "/status":
        console.print(_status_panel())
        return session_id
    if cmd == "/approve":
        return ("approve_toggle", not auto_approve)
    if cmd == "/remember":
        if not arg:
            console.print("[red]usage: /remember <fact>[/]")
            return session_id
        from .tools.memory_tools import remember

        res = asyncio.run(remember(ToolContext(settings=get_settings()), content=arg, kind="fact"))
        console.print(f"[green]{res.output}[/]")
        return session_id
    if cmd == "/ingest":
        if not arg:
            console.print("[red]usage: /ingest <path>[/]")
            return session_id
        from .tools.rag import rag_ingest

        res = asyncio.run(rag_ingest(ToolContext(settings=get_settings()), path=arg))
        console.print(Panel(res.output, title="ingest", border_style="cyan"))
        return session_id
    console.print(f"[red]unknown command {cmd} — try /help[/]")
    return session_id


def _status_panel() -> Panel:
    settings = get_settings()
    lines = [f"model      : {settings.model}", f"workspace  : {settings.workspace}"]
    try:
        from .llm import LLMClient

        ok = asyncio.run(LLMClient().health())
        lines.append(f"llm server : {'ok' if ok else 'DOWN'}  ({settings.llm_base_url})")
    except Exception as exc:  # noqa: BLE001
        lines.append(f"llm server : error {exc}")
    try:
        from .db import fetchval

        val = fetchval("SELECT count(*) FROM memories")
        lines.append(f"memories   : {val}")
        docs = fetchval("SELECT count(*) FROM documents")
        lines.append(f"documents  : {docs}")
        lines.append("database   : ok")
    except Exception as exc:  # noqa: BLE001
        lines.append(f"database   : DOWN ({str(exc)[:80]})")
    return Panel("\n".join(lines), title="status", border_style="cyan")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="claw", description="Claw — local-first AI agent")
    sub = parser.add_subparsers(dest="command")

    p_chat = sub.add_parser("chat", help="interactive chat")
    p_chat.add_argument("--session", type=int, default=None)
    p_chat.add_argument("--auto-approve", action="store_true")

    p_ask = sub.add_parser("ask", help="one-shot question")
    p_ask.add_argument("text", nargs="+")
    p_ask.add_argument("--session", type=int, default=None)

    p_ingest = sub.add_parser("ingest", help="ingest files into the vector store")
    p_ingest.add_argument("path")

    sub.add_parser("status", help="service status")
    sub.add_parser("memory", help="list memories")
    sub.add_parser("docs", help="list ingested documents")
    sub.add_parser("skills", help="list skills")

    args = parser.parse_args(argv)
    command = args.command or "chat"

    if command == "status":
        console.print(_status_panel())
        return 0
    if command == "memory":
        handle_command("/memory", "", 0, False)
        return 0
    if command == "docs":
        handle_command("/docs", "", 0, False)
        return 0
    if command == "skills":
        handle_command("/skills", "", 0, False)
        return 0
    if command == "ingest":
        from .tools.rag import rag_ingest
        from .tools.base import ToolContext

        ensure_dirs()
        res = asyncio.run(rag_ingest(ToolContext(settings=get_settings()), path=args.path))
        console.print(res.output)
        return 0 if res.ok else 1
    if command == "ask":
        ensure_dirs()
        text = " ".join(args.text)
        state: dict[str, Any] = {}

        async def on_event(event: dict[str, Any]) -> None:
            _render_event(event, state)

        async def run() -> None:
            agent = Agent(on_event=on_event)
            async for _ in agent.run(text, session_id=args.session):
                pass

        asyncio.run(run())
        final = state.get("final")
        if final and not state.get("streaming"):
            console.print(Panel(Markdown(final), title="claw", border_style="cyan"))
        return 0

    return asyncio.run(chat_loop(args.session, args.auto_approve))


if __name__ == "__main__":
    sys.exit(main())
