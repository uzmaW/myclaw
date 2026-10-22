"""Drive the Claw web UI in headless Chrome and capture a screenshot.

Start Chrome first (profile + logs stay in this folder):

    setsid nohup google-chrome --headless=new --disable-gpu --no-sandbox \\
      --remote-debugging-port=9333 --remote-allow-origins=* \\
      --user-data-dir=$PWD/tmp/chromeprof --window-size=1500,950 --hide-scrollbars \\
      http://127.0.0.1:8787/ > tmp/chrome.log 2>&1 < /dev/null & disown

Then:  python3 tools/demo/live_chat.py "<prompt>" tmp/claw_ui.png

Notes: headless Chrome repaints lazily — the script toggles document zoom a few times
before Page.captureScreenshot, otherwise the PNG shows a stale frame. DOM assertions
(read via Runtime.evaluate) are the ground truth when a capture looks wrong.
"""

import base64
import json
import sys
import time
import urllib.request

import websocket

PORT = 9333
PROMPT = sys.argv[1] if len(sys.argv) > 1 else "How many rows are in uploads/sales_q1_q2_2026.csv?"
OUT = sys.argv[2] if len(sys.argv) > 2 else "tmp/claw_ui.png"

targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json"))
page = [t for t in targets if t.get("type") == "page" and "8787" in t.get("url", "")][0]
ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=60)
seq = 0


def call(method, params=None, await_promise=True):
    global seq
    seq += 1
    ws.send(
        json.dumps(
            {
                "id": seq,
                "method": method,
                "params": dict(
                    params or {},
                    **({"awaitPromise": await_promise, "returnByValue": True} if method == "Runtime.evaluate" else {}),
                ),
            }
        )
    )
    while True:
        msg = json.loads(ws.recv())
        if msg.get("id") == seq:
            result = msg.get("result", {})
            if method == "Runtime.evaluate":
                if "exceptionDetails" in result:
                    return {"error": result["exceptionDetails"].get("text")}
                return result["result"].get("value")
            return result


call("Page.reload", {})
time.sleep(3)
print("boot:", call("Runtime.evaluate", {"expression": "typeof send"}))
print(
    "send:",
    call(
        "Runtime.evaluate",
        {
            "expression": "(()=>{const i=document.querySelector('#input'); i.value="
            + json.dumps(PROMPT)
            + "; send(); return 'sent';})()"
        },
    ),
)

deadline = time.time() + 420
status = None
while time.time() < deadline:
    time.sleep(5)
    status = call(
        "Runtime.evaluate",
        {
            "expression": "({busy:state.busy, sid:state.sessionId, "
            "msgs:document.querySelectorAll('#feed .msg').length, "
            "tools:document.querySelectorAll('#feed details.tool').length, "
            "running:[...document.querySelectorAll('#feed details.tool .out')].filter(o=>o.textContent.includes('running')).length})"
        },
    )
    print("poll:", status)
    if status and status.get("busy") is False and status.get("msgs", 0) >= 3:
        break

call("Runtime.evaluate", {"expression": "document.querySelector('#feed').scrollTop=0; true"})
# force a compositor repaint — headless frames otherwise stay stale after reload
call(
    "Emulation.setDeviceMetricsOverride",
    {"width": 1500, "height": 950, "deviceScaleFactor": 1, "mobile": False},
)
time.sleep(1.5)
shot = call("Page.captureScreenshot", {"format": "png"})
open(OUT, "wb").write(base64.b64decode(shot["data"]))
print("saved", OUT, status)
ws.close()
