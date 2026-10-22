"""Warm the prompt cache for the recorded scenes 1-4 (scene 5 stays cold by design).

Same prompts as tools/demo/record_demo.py SCENES, auto-approved, logged to
tmp/warmup_scenes.log with the tools each prompt fired.

Usage: python3 tools/demo/warmup_scenes.py
"""

import json
import time
import urllib.request

BASE = "http://127.0.0.1:8787"
PROMPTS = [
    ("1 csv", "Profile sales_q1_q2_2026.csv and tell me the total revenue by region."),
    ("2 rag", "What does the Claw platform handbook say about tool approvals?"),
    ("3 shell", "Use run_shell to run `uname -a` and tell me the kernel version."),
    ("4 chart", "Make a bar chart of total revenue by region from the sales CSV."),
]


def chat(message: str, auto_approve: bool = True, timeout: float = 900) -> dict:
    req = urllib.request.Request(
        f"{BASE}/api/chat",
        data=json.dumps({"message": message, "auto_approve": auto_approve}).encode(),
        headers={"Content-Type": "application/json"},
    )
    started = time.time()
    tools: list[str] = []
    session_id = None
    error = None
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            line = raw.decode().strip()
            if not line:
                continue
            ev = json.loads(line)
            if ev.get("type") == "tool_start":
                tools.append(ev["tool"])
            elif ev.get("type") == "done":
                session_id = ev.get("session_id")
            elif ev.get("type") == "error":
                error = ev.get("message")
    return {"elapsed": time.time() - started, "tools": tools, "session": session_id, "err": error}


for tag, prompt in PROMPTS:
    print(f"[{tag}] {prompt}", flush=True)
    res = chat(prompt)
    print(f"   {res['elapsed']:.1f}s  tools={res['tools']}  session={res['session']}  "
          f"err={res['err']}", flush=True)

print("scenes warmup done", flush=True)
