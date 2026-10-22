"""Verify the chart prompt now succeeds after the make_chart guidance fix.

Sends the scene-4 prompt, logs every tool call with ok flag, and checks that a
fresh PNG appeared in data/outputs/.

Usage: python3 tools/demo/verify_chart.py
"""

import json
import time
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8787"
ROOT = Path(__file__).resolve().parents[2]
PROMPT = "Make a bar chart of total revenue by region from the sales CSV."

started = time.time()
req = urllib.request.Request(
    f"{BASE}/api/chat",
    data=json.dumps({"message": PROMPT, "auto_approve": True}).encode(),
    headers={"Content-Type": "application/json"},
)
tools: list[tuple[str, bool, str]] = []
events: list[str] = []
with urllib.request.urlopen(req, timeout=900) as resp:
    for raw in resp:
        line = raw.decode().strip()
        if not line:
            continue
        ev = json.loads(line)
        t = ev.get("type")
        if t == "tool_start":
            events.append(ev["tool"])
        elif t == "tool_result":
            tools.append((ev["tool"], bool(ev.get("ok")), str(ev.get("output"))[:160]))
        elif t == "error":
            print("ERROR:", ev.get("message"))

elapsed = time.time() - started
print(f"{elapsed:.1f}s  events={events}")
for name, ok, out in tools:
    print(f"  {'ok  ' if ok else 'FAIL'} {name}: {out}")

pngs = sorted((ROOT / "data" / "outputs").glob("*.png"), key=lambda p: p.stat().st_mtime)
newest = pngs[-1] if pngs else None
if newest:
    age = time.time() - newest.stat().st_mtime
    print(f"newest chart: {newest.name}  ({age:.0f}s old)")
else:
    print("no PNG in data/outputs")
