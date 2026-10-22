"""Record a customer-facing demo video of Claw (Playwright + system Chrome).

Walks through the product story at an unhurried pace and writes a raw WebM to
tmp/video_raw/. Polish it to an MP4 with tools/demo/polish_video.py.

Usage: python3 tools/demo/record_demo.py
"""

import asyncio
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[2]
URL = "http://127.0.0.1:8787/"
RAW_DIR = ROOT / "tmp" / "video_raw"
VW, VH = 1440, 900
TYPE_DELAY = 75  # ms per keystroke — unhurried, readable

SCENES = [
    ("Local-first — every token stays on this machine", None, False),
    ("1 · Ask a question about your CSV",
     "Profile sales_q1_q2_2026.csv and tell me the total revenue by region.", False),
    ("2 · Ground the answer in a PDF you uploaded",
     "What does the Claw platform handbook say about tool approvals?", False),
    ("3 · Privileged tools ask you first",
     "Use run_shell to run `uname -a` and tell me the kernel version.", True),
    ("4 · Charts land in your workspace",
     "Make a bar chart of total revenue by region from the sales CSV.", False),
    ("5 · Memory that survives the session",
     "Remember that our best-selling product is Claw Lite.", False),
]

LABEL_CSS = """
.scene-label{position:fixed;left:28px;bottom:28px;z-index:9999;padding:14px 22px;
 border-radius:12px;background:rgba(12,16,28,.92);border:1px solid rgba(120,150,255,.35);
 color:#e8ecff;font:500 22px/1.35 ui-sans-serif,system-ui,sans-serif;letter-spacing:.2px;
 box-shadow:0 12px 40px rgba(0,0,0,.45);opacity:0;transition:opacity .6s ease}
.scene-label.on{opacity:1}
"""


async def label(page, text: str, hold: float = 3.2) -> None:
    await page.evaluate(
        """([text, css]) => {
            let s = document.getElementById('demo-label-style');
            if (!s) { s = document.createElement('style'); s.id='demo-label-style'; s.textContent=css; document.head.appendChild(s); }
            let d = document.getElementById('demo-label');
            if (!d) { d = document.createElement('div'); d.id='demo-label'; d.className='scene-label'; document.body.appendChild(d); }
            d.textContent = text; d.classList.remove('on');
            requestAnimationFrame(() => requestAnimationFrame(() => d.classList.add('on')));
        }""",
        [text, LABEL_CSS],
    )
    await page.wait_for_timeout(int(hold * 1000))


async def hide_label(page) -> None:
    await page.evaluate("document.getElementById('demo-label')?.classList.remove('on')")
    await page.wait_for_timeout(700)


async def settle(page) -> None:
    """Let the answer rest, show the whole exchange, end on the newest answer."""
    await page.wait_for_timeout(2500)
    await page.evaluate("document.querySelector('#feed').scrollTop = 1e7")
    await page.wait_for_timeout(3000)
    await page.evaluate("document.querySelector('#feed').scrollTop = 0")
    await page.wait_for_timeout(2500)
    await page.evaluate("document.querySelector('#feed').scrollTop = 1e7")
    await page.wait_for_timeout(3000)


async def send_and_wait(page, text: str, wants_approval: bool) -> None:
    box = page.locator("#input")
    await box.click()
    await box.fill("")
    await box.press_sequentially(text, delay=TYPE_DELAY)
    await page.wait_for_timeout(600)
    await page.locator("#send").click()
    if not await page.evaluate("state.busy"):
        await page.wait_for_function("() => state.busy === true", timeout=8000)

    if wants_approval:
        await page.wait_for_function(
            "() => document.querySelector('#modal').classList.contains('show') || state.busy === false",
            timeout=900_000,
        )
        if await page.evaluate("document.querySelector('#modal').classList.contains('show')"):
            await page.wait_for_timeout(4000)  # let the viewer read the dialog
            await page.locator("#apAllow").click()

    await page.wait_for_function("() => state.busy === false", timeout=900_000)


async def run() -> int:
    if RAW_DIR.exists():
        shutil.rmtree(RAW_DIR)
    RAW_DIR.mkdir(parents=True)

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path="/usr/bin/google-chrome",
            headless=False,
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                f"--window-size={VW + 20},{VH + 110}",
                "--hide-scrollbars",
            ],
        )
        context = await browser.new_context(
            viewport={"width": VW, "height": VH},
            record_video_dir=str(RAW_DIR),
            record_video_size={"width": VW, "height": VH},
        )
        page = await context.new_page()
        await page.goto(URL, wait_until="domcontentloaded")
        await page.wait_for_function(
            "() => document.querySelector('#dLlm').className.includes('on')", timeout=60_000
        )

        for i, (title, prompt, approval) in enumerate(SCENES):
            print(f"scene {i}: {title}", flush=True)
            started = time.time()
            await label(page, title, 3.2)
            if prompt:
                await send_and_wait(page, prompt, approval)
                await settle(page)
            else:
                await page.wait_for_timeout(2500)
            await hide_label(page)
            print(f"   done in {time.time() - started:.0f}s", flush=True)

        # closing: reload so the dashboard shows the persisted session, memory and outputs
        await page.reload(wait_until="domcontentloaded")
        await page.wait_for_function(
            "() => document.querySelector('#dLlm').className.includes('on')", timeout=60_000
        )
        await label(page, "Sessions, files and memory — all persisted locally", 3.2)
        await page.wait_for_timeout(2500)
        first = page.locator("#sessions .item").first
        await first.click()
        await page.wait_for_function(
            "() => document.querySelectorAll('#feed .msg').length > 0", timeout=30_000
        )
        await page.wait_for_timeout(4000)
        await hide_label(page)

        await context.close()  # finalises the WebM
        await browser.close()

    videos = sorted(RAW_DIR.glob("*.webm"))
    print("recorded:", [str(v) for v in videos], flush=True)
    return verify_geometry(videos[0]) if videos else 1


def verify_geometry(video: Path) -> int:
    """Fail loudly if Chrome's surface was smaller than the video (grey bands)."""
    frame = RAW_DIR / "_check.jpg"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", "6", "-i", str(video),
         "-frames:v", "1", "-q:v", "3", str(frame), "-y"],
        check=True,
    )
    im = Image.open(frame).convert("L")
    px = im.load()
    w, h = im.size
    grey = 129
    xs = [x for x in range(w - 1, -1, -1) if abs(px[x, 100] - grey) > 12] or [0]
    ys = [y for y in range(h - 1, -1, -1) if abs(px[100, y] - grey) > 12] or [0]
    painted = (xs[0] + 1, ys[0] + 1)
    print(f"geometry: video {w}x{h}  painted {painted[0]}x{painted[1]}", flush=True)
    frame.unlink(missing_ok=True)
    if painted[0] < w - 8 or painted[1] < h - 8:
        print("grey bands detected — the Chrome window was resized during the take; "
              "re-run record_demo.py", file=sys.stderr, flush=True)
        return 2
    return 0


def main() -> int:
    return asyncio.run(run()) or 0


if __name__ == "__main__":
    sys.exit(main())
