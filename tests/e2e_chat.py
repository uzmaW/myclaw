"""End-to-end client: streams NDJSON events from POST /api/chat.

Usage (from the host, after `docker compose up -d`):
    python3 tests/e2e_chat.py "total revenue by region?"
    python3 tests/e2e_chat.py --session 1 "follow-up question"
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request

BASE = "http://localhost:8787"


def _resolve(approval_id: str, approve: bool) -> None:
    req = urllib.request.Request(
        f"{BASE}/api/approvals/{approval_id}",
        data=json.dumps({"approve": approve}).encode(),
        headers={"Content-Type": "application/json"},
    )
    urllib.request.urlopen(req, timeout=30).read()


def chat(
    message: str,
    session_id: int | None = None,
    auto_approve: bool = False,
    answer_requests: str | None = None,
) -> dict:
    payload = json.dumps(
        {"message": message, "session_id": session_id, "auto_approve": auto_approve}
    ).encode()
    req = urllib.request.Request(
        f"{BASE}/api/chat", data=payload, headers={"Content-Type": "application/json"}
    )
    summary = {"tokens": 0, "tools": [], "text": "", "session_id": None, "errors": []}
    with urllib.request.urlopen(req, timeout=1800) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = ev.get("type")
            if kind == "start":
                summary["session_id"] = ev.get("session_id")
                print(f"[start] session={ev['session_id']} memories={len(ev.get('memories') or [])} skills={ev.get('skills')}")
            elif kind == "token":
                summary["tokens"] += 1
                print(ev.get("text", ""), end="", flush=True)
            elif kind == "tool_start":
                print(f"\n[tool →] {ev.get('tool')} {json.dumps(ev.get('arguments'))[:160]}")
            elif kind == "tool_result":
                out = (ev.get("output") or "").replace("\n", " ")[:300]
                print(f"[tool ←] {ev.get('tool')} ok={ev.get('ok')} {ev.get('duration_ms')}ms :: {out}")
                summary["tools"].append(ev.get("tool"))
            elif kind == "assistant_partial":
                print(f"\n[thinking] {(ev.get('text') or '')[:200]}")
            elif kind == "assistant":
                if ev.get("text"):
                    summary["text"] = ev["text"]
            elif kind == "approval_request":
                print(f"[approval requested] {ev.get('tool')} id={ev.get('id')} "
                      f"args={json.dumps(ev.get('arguments'))[:200]}")
                if answer_requests in {"allow", "deny"}:
                    _resolve(ev["id"], answer_requests == "allow")
                    print(f"[approval answered] {answer_requests}")
            elif kind == "error":
                summary["errors"].append(ev.get("message"))
                print(f"\n[error] {ev.get('message')}")
            elif kind == "done":
                print(f"\n[done] steps={ev.get('steps')}")
                if ev.get("text") and not summary["text"]:
                    summary["text"] = ev["text"]
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("message")
    ap.add_argument("--session", type=int, default=None)
    ap.add_argument("--auto-approve", action="store_true")
    ap.add_argument("--answer-requests", choices=["allow", "deny"], default=None,
                    help="respond to approval requests as they arrive (auto_approve stays off)")
    args = ap.parse_args()
    result = chat(args.message, args.session, args.auto_approve, args.answer_requests)
    print("\n=== FINAL ANSWER ===")
    print(result["text"])
    print(f"=== tools: {result['tools']} | tokens: {result['tokens']} | errors: {result['errors']}")
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
