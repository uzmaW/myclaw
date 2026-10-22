"""Warm the llama-server prompt cache and verify which tools each demo prompt triggers.

Runs the demo prompts once (auto-approving) before the screen recording so the
recorded turns hit the prefix cache instead of re-processing ~3.3k tokens.

Usage: python3 tools/demo/warmup.py
"""

import json
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8787"
PROMPTS = [
    "Profile sales_q1_q2_2026.csv and tell me the total revenue by region.",
    "What does the Claw platform handbook say about tool approvals?",
    "Use run_shell to run `uname -a` and tell me the kernel version.",
    "Make a bar chart of total revenue by region from the sales CSV.",
    "Remember that our best-selling product is Claw Lite.",
    "Profile sales_q1_q2_2026.csv and tell me the total revenue by region.",
]


def chat(message: str, auto_approve: bool = True, timeout: float = 900) -> dict:
    req = urllib.request.Request(
        f"{BASE}/api/chat",
        data=json.dumps({"message": message, "auto_approve": auto_approve}).encode(),
        headers={"Content-Type": "application/json"},
    )
    started = time.time()
    events: dict[str, int] = {}
    tools: list[str] = []
    session = None
    error = None
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for line in resp:
            line = line.decode().strip()
            if not line:
                continue
            ev = json.loads(line)
            events[ev.get("type", "?")] = events.get(ev.get("type", "?"), 0) + 1
            if ev.get("type") in ("tool_start",):
                tools.append(ev.get("tool", "?"))
            if ev.get("type") == "done":
                session = ev.get("session_id")
            if ev.get("type") == "error":
                error = ev.get("message")
    return {"secs": round(time.time() - started, 1), "tools": tools, "session": session, "events": events, "error": error}


def main() -> int:
    for i, p in enumerate(PROMPTS, 1):
        print(f"[{i}/{len(PROMPTS)}] {p}", flush=True)
        try:
            r = chat(p)
        except Exception as exc:  # noqa: BLE001
            print("   FAILED:", exc, flush=True)
            return 1
        print(f"   {r['secs']}s  tools={r['tools']}  session={r['session']}  err={r['error']}", flush=True)
        if r["error"]:
            return 1
    print("warmup done", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
