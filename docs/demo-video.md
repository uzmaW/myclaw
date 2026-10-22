# Recording the demo video

The customer-facing demo is recorded from the **real** running stack — no mock-ups, no scripted
clicks faked in an editor. The tooling lives in `tools/demo/`; its outputs (raw WebM, extracted
frames, logs) land in `tmp/`, which is git-ignored:

| Script | Purpose | Output |
|---|---|---|
| `tools/demo/warmup.py` | run each demo prompt once beforehand (auto-approving) so the recording hits the llama.cpp prefix cache; also logs which tools each prompt actually fires | `tmp/warmup.log` |
| `tools/demo/record_demo.py` | Playwright + system Chrome, 1440×900, scene-by-scene recording with animated captions | `tmp/video_raw/*.webm` |
| `tools/demo/polish_video.py` | drop dead air (frames where nothing changes), re-encode | `tmp/claw_demo.mp4` |

## Prerequisites

```bash
pip install --user playwright pillow
# Chrome is driven directly (channel="chrome"); ffmpeg comes from Playwright's browser cache:
#   ~/.cache/ms-playwright/ffmpeg-1011/ffmpeg-linux  →  symlink to /usr/bin/ffmpeg
```

Stack must be healthy: `curl -s http://localhost:8787/api/status` → all `true`.

## The scenes

Captions are injected as a fixed-position label (`.scene-label`) at the bottom-left, fading in
and out between scenes.

| # | Caption | Prompt | Watch for |
|---|---|---|---|
| — | *Local-first — every token stays on this machine* | (intro hold) | header: model chip, green llm/embed/postgres dots |
| 1 | *Ask a question about your CSV* | `Profile sales_q1_q2_2026.csv and tell me the total revenue by region.` | `list_files` → `profile_csv` → `query_data` cards, then the answer |
| 2 | *Ground the answer in a PDF you uploaded* | `What does the Claw platform handbook say about tool approvals?` | `read_pdf` card, quoted handbook text |
| 3 | *Privileged tools ask you first* | ``Use run_shell to run `uname -a` and tell me the kernel version.`` | **Approval required** dialog → *Allow once* → `run_shell` → kernel version |
| 4 | *Charts land in your workspace* | `Make a bar chart of total revenue by region from the sales CSV.` | `make_chart` card; PNG appears under **Workspace** |
| 5 | *Memory that survives the session* | `Remember that our best-selling product is Claw Lite.` | new row in **Long-term memory** |
| — | (closing) | reload + open the newest session | history, answer, memory panel |

Prompts are typed at 75 ms/keystroke — deliberately unhurried. Each scene waits for the real
`done` event (not a timer), with a configurable ceiling, so a slow turn never desynchronises
the captions.

## Run it

```bash
# 1. warm the prompt cache and confirm the tools each prompt fires
python3 tools/demo/warmup.py     # → tmp/warmup.log  (expect tools=[…], err=None)

# 2. record (a Chrome window opens on DISPLAY=:0; 20–40 min wall clock)
python3 tools/demo/record_demo.py   # → tmp/video_raw/*.webm
                                 # exits 2 if the take has grey bands (window resized)

# 3. compress dead air and encode
python3 tools/demo/polish_video.py  # → tmp/claw_demo.mp4

# 4. verify
ffprobe -v error -show_entries format=duration -of csv=p=0 tmp/claw_demo.mp4
```

**Before recording, clear the sidebar** so the session list is clean for the camera:

```bash
for id in $(curl -s localhost:8787/api/sessions | python3 -c "import sys,json;print(' '.join(str(r['id']) for r in json.load(sys.stdin)))"); do
  curl -s -X DELETE localhost:8787/api/sessions/$id >/dev/null
done
```

(Memories and knowledge-base documents are left in place — they make the closing scene richer.)

## How polishing works

`tools/demo/polish_video.py` extracts frames at 5 fps, downscales to 360×225 and calls a frame "changed"
when ≥40 pixels differ by ≥24 grey levels. Runs of unchanged frames longer than `CAP = 4.0 s`
are model-thinking time; each such run collapses to a single held frame whose display time is
capped at `CAP`, so every wait becomes a 4-second beat instead of a 3-minute gap. The result is
re-encoded at 25 fps (H.264, `preset faster`, `crf 21`, `yuv420p`, `faststart`) — the viewer
sees the typing, streaming tokens and tool cards at real speed, never the wait.

Shipped take: **2110 s raw → 287 s at `CAP=4`** (~4 min 47 s: scene 1 holds most of it because
its answer streams live), scene-by-scene roughly 4.8 / 170 / 36 / 25 / 18 / 20 / 12 s. Existing
frames in `tmp/video_frames/` are reused on re-runs (`--keep-frames` stops the script deleting
them), so tuning `CAP` and re-encoding costs minutes, not a full re-extract.

Tune: `CAP` (seconds of breathing room per wait), `STRONG`/`MIN_PIX` (sensitivity to small
changes), `EXTRACT_FPS`.

## Reading `tmp/warmup.log`

```
[4/6] Make a bar chart of total revenue by region from the sales CSV.
   614.0s  tools=['list_files', 'profile_csv', 'query_data', 'make_chart', …]  session=59  err=None
```

`err=None` means the HTTP call succeeded; the `tools=[…]` list is the ground truth for what the
video will show. If a prompt fires the wrong tool (or loops on a failure), fix the prompt or the
tool guidance in `claw/skills/csv-analysis.md` and re-run the warmup **before** recording.

## Troubleshooting

* **Grey bands / clipped sidebars** — Chrome's window was smaller than `record_video_size`
  (1440×900). The screen here is 1366×768, so the window must keep its requested size;
  `record_demo.py` measures the take and exits 2 when it detects padding — re-run it, and make
  sure nothing (window snapping, another maximised window) resized Chrome during the take.
* **Frames look stale / capture lags** — prefer headed Chrome (a real window) over headless;
  after recording, extract a few frames (`ffmpeg -i out.webm -vf fps=1 f_%03d.png`) and view
  them before trusting the capture.
* **Playwright can't find ffmpeg** — symlink the cached binary (see Prerequisites); it is needed
  to write the WebM.
* **A scene times out** — the model is cold (cache invalidated by a memory/file/skill change).
  Re-run `tools/demo/warmup.py` and record again.
* **`model error: request (N tokens) exceeds the available context size` in the feed** — the turn
  is bigger than `CLAW_LLM_CTX` (20 tool schemas + a 14-message history land near 6.3k). Set
  `CLAW_LLM_CTX=12288` in `.env`, `docker compose up -d llm`, re-run `tools/demo/warmup.py`, and
  re-record: that take has no answer after the failing tool card and cannot be salvaged.
* **Approval dialog didn't show** — the *auto-approve* header toggle was left on; reload the page
  and check it is off.
* **Output is still 20 minutes long** — `tools/demo/polish_video.py` reuses frames already in
  `tmp/video_frames/`; delete that folder so it re-extracts from the new take.
