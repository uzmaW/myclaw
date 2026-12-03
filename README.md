# CLAW — a local-first agent on consumer hardware

A persistent AI assistant (a "Claw") that runs **entirely on your own machine**: a small open
model served by llama.cpp, tools for real work (CSV/Excel, PDF, Python, shell), a **skills**
layer of repeatable markdown workflows, and long-term **memory** stored in Postgres + pgvector.
No cloud APIs, no data leaving the box.

Built on the three-tier stack:

| Tier | What it is here |
|------|-----------------|
| **Tools** | 25 registered tools — file I/O, `profile_csv` / `query_data` (DuckDB) / `make_chart`, `forecast_series` (backtested projections), `read_pdf` / `pdf_tables`, `run_python`, gated `run_shell`, `rag_ingest` / `rag_search`, `remember` / `recall_memory`, `send_email` (Go SMTP sender), `delegate` (sub-agents) |
| **Skills** | `claw/skills/*.md` — self-contained workflows injected into the system prompt (`csv-analysis`, `pdf-workflow`, `rag-retrieval`, `report-writer`, `forecasting`, always-on `tool-discipline`) |
| **Sub-agents** | `claw/core/subagents.py` — `data_analyst` and `forecasting_specialist` run their own tool loop with a narrow tool set and return one written report |
| **Claw** | the agent loop: streams a completion, dispatches tool calls, enforces approval gates, recalls memory, persists every session |

## Services

```
┌ docker compose ───────────────────────────────────────────────────────────┐
│                                                                            │
│  claw        FastAPI + rich CLI  :8787   agent loop, web UI, uploads       │
│    │                                                                      │
│    ├── llm        llama.cpp server  :8085  local GGUF chat model (--jinja) │
│    ├── llm-embed  llama.cpp server  :8086  sentence-transformer-mini 384-d │
│    └── db         pgvector/pg16     :5436  sessions, memories, doc chunks  │
│                                                                            │
│  model files are bind-mounted read-only from CLAW_MODEL_DIR                │
└────────────────────────────────────────────────────────────────────────────┘
```

## Quickstart

```bash
cp .env.example .env          # then edit CLAW_MODEL_DIR / CLAW_MODEL if needed
docker compose up -d --build
open http://localhost:8787    # web UI
```

Full guides live in [`docs/`](docs/README.md): [getting started](docs/getting-started.md) ·
[web UI](docs/web-ui.md) · [architecture](docs/architecture.md) · [HTTP API](docs/api.md) ·
[tools & skills](docs/tools-and-skills.md) · [CLI](docs/cli.md) ·
[configuration & operations](docs/operations.md) · [demo video](docs/demo-video.md).

CLI (same engine, same memory):

```bash
docker compose run --rm -it claw python -m claw.cli chat      # interactive REPL
docker compose run --rm -T claw python -m claw.cli status     # service health
docker compose run --rm -T claw python -m claw.cli ingest data/uploads
docker compose run --rm -T claw python -m claw.cli ask "profile sales.csv"
```

Web API smoke test / scripted runs:

```bash
python3 tests/e2e_chat.py "grand total revenue by region"        # streams NDJSON
python3 tests/e2e_chat.py "run ls -la" --answer-requests allow    # approve at runtime
```

## Using it

Upload a CSV/PDF in the left panel (auto-ingested into the vector store), then ask:

- *"profile the sales CSV, grand total revenue and revenue by region"*
- *"which privileged tools require approval, per the handbook?"* (RAG over an ingested PDF)
- *"chart revenue by region and save it"* → PNG lands in `data/outputs/`
- *"remember that my company is Acme Analytics"* → stored, recalled in later sessions

**CLI slash commands:** `/new /sessions /use <id> /docs /memory /skills /tools /status /
/remember <fact> /ingest <path> /approve /quit`

**Approval gates:** `run_shell`, `delete_file`, `rag_forget` are `privileged` — the web UI pops
an allow/deny dialog, the CLI prompts, and a denial is reported back to the model as
`The user denied this action`.

## Configuration (`.env`, all `CLAW_*`)

| Variable | Default | Notes |
|---|---|---|
| `CLAW_MODEL_DIR` | `/mnt/UUI_HD/.../models` | host folder with GGUF models (read-only mount) |
| `CLAW_MODEL` | `Jan-v3.5-4B-Q4_K_XL` | sub-folder of `CLAW_MODEL_DIR` used for chat |
| `CLAW_EMBED_MODEL` | `sentence-transformer-mini` | 384-dim embeddings, runs locally |
| `CLAW_LLM_CTX` / `CLAW_LLM_THREADS` | `12288` / `6` | ctx covers a full ~6.3k-token turn; threads measured: 6 > 4 > 8 on this chip |
| `CLAW_LLM_EXTRA_ARGS` | `--jinja --no-webui` | `--jinja` gives native OpenAI-style `tool_calls` |
| `CLAW_MAX_STEPS` | `8` | tool-round budget per user turn |
| `CLAW_AUTO_APPROVE` | `0` | `1` skips approval prompts (fine for a sandbox) |
| `CLAW_LLM_TIMEOUT` | `900` | seconds one LLM call may take — CPU prompt prefill needs minutes |
| `CLAW_DEBUG` | `0` | `1` adds the Python traceback to tool failures |
| Ports | `8787` web, `8085` llm, `8086` embed, `5436` db | all overridable |

## Measured performance (this machine)

CPU-only inference on an **Intel i7-10510U (4 cores / 8 threads), 15 GB RAM, MX130 unused**:

| Model | prompt eval | generation | native tool calls |
|---|---|---|---|
| `Jan-v3.5-4B-Q4_K_XL` (default, 3.0 GB) | ~18 tok/s | ~6.7 tok/s | yes (`--jinja`) |
| `qwen2_5-coder-7b-instruct-q4_k_m` (4.7 GB) | ~12 tok/s | ~3.4 tok/s | via fallback parser |

Practical implications:

* **The first turn is the slow one.** System prompt ≈ 970 tokens, but the 20 tool JSON schemas
  add ≈ 2 400, so step one processes ≈ 3 300 tokens (~22 tok/s → 2–3 min cold, longer when the
  host is busy). After that llama-server's prefix cache serves each tool step with a ~50-token
  delta, so follow-up steps are seconds, not minutes.
* **`--threads 6` is the sweet spot here** (generation measured 7.1 tok/s vs 6.5 at 4 and 4.2 at 8 —
  hyperthreading contends on this chip). Set `CLAW_LLM_THREADS` to your physical core count and
  measure before changing it.
* Keep the system prompt lean, start with a 4B model, and expect ~2× slower turns when other
  containers on the box are busy.

## Tests & lint

```bash
docker compose exec claw python -m pytest -q          # 27 unit tests, no model needed
docker compose exec claw ruff check claw tests --select F,E9
docker compose exec claw python -m compileall -q claw
```

`tests/e2e_chat.py` drives the real stack (model + DB) end to end.

## Layout

```
claw/
  config.py            settings (CLAW_* env)
  db.py                psycopg3 helpers, ::vector handling
  llm/client.py        streaming OpenAI client + tool-call fallback parser
  core/agent.py        the agent loop, system prompt, approvals wiring
  core/session.py      session/message persistence, OpenAI-format history
  core/memory.py       semantic memory recall + workspace inventory
  core/skills.py       markdown skill loader/selector
  core/subagents.py    specialist sub-agents (data_analyst, forecasting_specialist)
  tools/               files, data (pandas/DuckDB/matplotlib), forecasting, pdf, exec,
                       rag, memory, mail (Go sender), sub-agent delegation
  skills/*.md          workflow skills
  cli.py               rich REPL
  web/                 FastAPI (NDJSON streaming) + single-file web UI
emailer/               Go SMTP sender for the send_email tool (stdlib only)
scripts/init-db.sql    pgvector schema
tests/                 unit tests + e2e client
tools/demo/            demo tooling: warmup, Playwright recorder, MP4 polisher
tmp/                   scratch for the demo run (raw WebM, frames, logs) — git-ignored
data/                  workspace: uploads/, outputs/
```

## Troubleshooting

* **`input (N tokens) is larger than ... (512 tokens)` from `llm-embed`** — the embedding model's
  `n_ctx_train` is 512, so `--ctx-size` cannot raise it. Chunks are capped at 800 chars
  (`CLAW_CHUNK_SIZE`) for this reason.
* **Model loads but answers are ~3 tok/s** — check `docker compose ps`: two chat models loaded at
  once will fight for the same cores. Only one `llm` service should run.
* **`exec llama-server: not found` (exit 127)** — the image's binary lives at `/app/llama-server`
  and is not on `PATH`; the compose command uses the absolute path.
* **Host shell hangs on `/mnt/UID...`** — if the model volume lives on an external/FUSE drive that
  stalls, remove it from `PATH` before running commands and re-mount it.
* **Wrong port already bound** — 5433–5435 and 11434 may already be in use on this box; the
  defaults here are 5436/8085/8086/8787.

## Security notes

* Tools resolve paths against `data/` and reject anything that escapes the workspace.
* `run_shell` has a small destructive-command denylist, runs with a scrubbed environment, a
  timeout, and always requires approval unless `CLAW_AUTO_APPROVE=1`.
* Long-term memory is written only by the `remember()` tool (never automatically scraped), the
  system prompt forbids storing secrets, and every entry can be deleted from `/memory` (CLI) or
  the web memory panel.
* Everything is local: no outbound calls except to services on this machine.
