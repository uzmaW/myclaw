# CLAW — a local-first agent on consumer hardware

A persistent AI assistant (a "Claw") that runs **entirely on your own machine**: a small open
model served by llama.cpp, tools for real work (CSV/Excel, PDF, Python, shell), a **skills**
layer of repeatable markdown workflows, and long-term **memory** stored in Postgres + pgvector.
No cloud APIs, no data leaving the box.

Built on the three-tier stack:

| Tier | What it is here |
|------|-----------------|
| **Tools** | 29 registered tools — file I/O, `profile_csv` / `query_data` (DuckDB) / `make_chart`, `forecast_series` (backtested projections), `read_pdf` / `pdf_tables`, `run_python`, gated `run_shell`, `rag_ingest` / `rag_search`, `remember` / `recall_memory`, `send_email` (Go SMTP sender), `delegate` (sub-agents) |
| **Skills** | `claw/skills/*.md` — self-contained workflows injected into the system prompt (`csv-analysis`, `pdf-workflow`, `rag-retrieval`, `report-writer`, `forecasting`, always-on `tool-discipline`) |
| **Sub-agents** | `claw/core/subagents.py` — `data_analyst` and `forecasting_specialist` run their own tool loop with a narrow tool set and return one written report |
| **Claw** | the agent loop: streams a completion, dispatches tool calls, enforces approval gates, recalls memory, persists every session |

## Services

```
┌ docker compose ───────────────────────────────────────────────────────────┐
│                                                                            │
│  claw        FastAPI + rich CLI  :8787   agent loop, web UI, uploads       │
│  mcp         MCP Server                 :8787/mcp  29 tools via MCP      │
│    │                                                                      │
│    ├── llm        llama.cpp server  :8085  local GGUF chat model (--jinja) │
│    ├── llm-embed  llama.cpp server  :8086  sentence-transformer-mini 384-d │
│    └── db         pgvector/pg16     :5436  sessions, memories, doc chunks  │
│                                                                            │
│  model files are bind-mounted read-only from CLAW_MODEL_DIR                │
└────────────────────────────────────────────────────────────────────────────┘
```

## Ecosystem Components

| Component | Language | Description | MCP Endpoint |
|-----------|----------|-------------|--------------|
| **CLAW (Python)** | Python | Local-first AI agent with 29 tools, skills, memory | `http://localhost:8787/mcp` |
| **MCP Desktop App** | Rust + React (Tauri) | Universal desktop client for ANY MCP server | Connects to any MCP server |
| **mcp-server-rust** | Rust | Production MCP server with pgvector, multi-tenancy | Standalone or embedded |
| **services/stockroom** | TypeScript (Cloudflare Workers) | Multi-tenant SaaS MCP service | `https://stockroom-sales.meenathemes.workers.dev/mcp` |
| **learn-mcp** | TypeScript | Tutorial: Building MCP servers on Cloudflare Workers | Step-by-step guide |

## Quickstart

### CLAW (Main Agent)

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

### MCP Desktop App (Universal Client)

```bash
cd mcp-desktop-app
npm install
npm run dev                    # Development mode with hot reload
# OR
npm run tauri build           # Build standalone executables
```

**✅ Built executables** (successfully compiled, in `src-tauri/target/release/bundle/`):
- **Linux**: `appimage/MCP Desktop_0.1.0_amd64.AppImage` (~87 MB) ✅ Ready
- **Debian/Ubuntu**: `deb/MCP Desktop_0.1.0_amd64.deb` (~2.5 MB) ✅ Ready
- **RHEL/Fedora**: `rpm/MCP Desktop-0.1.0-1.x86_64.rpm` (~2.5 MB) ✅ Ready

**Installation (Linux):**
```bash
# AppImage (portable, no installation needed)
./src-tauri/target/release/bundle/appimage/MCP\ Desktop_0.1.0_amd64.AppImage

# Debian/Ubuntu
sudo dpkg -i src-tauri/target/release/bundle/deb/MCP\ Desktop_0.1.0_amd64.deb

# RHEL/Fedora
sudo rpm -i src-tauri/target/release/bundle/rpm/MCP\ Desktop-0.1.0-1.x86_64.rpm
```

**CLI binary** (headless automation):
```bash
./src-tauri/target/release/mcp_cli --url http://localhost:8787/mcp tools
./src-tauri/target/release/mcp_cli --url http://localhost:8787/mcp call query_data '{"query":"SELECT * FROM data"}'
```

**Features:**
- Multi-server connection management
- Tool browser with interactive JSON argument forms
- Resource browser (`note://`, `skill://`, `ui://`)
- Prompt browser with argument support
- RPC log with request/response debugging
- Works with CLAW, Stockroom, any MCP 2026-07-28 server

### mcp-server-rust (Production MCP Server)

```bash
cd mcp-server-rust
./build.sh
# or
cargo build --release
```

Features:
- MCP 2026-07-28 protocol compliance
- Semantic search with pgvector
- Multi-tenancy with tenant isolation
- D1 database support
- Production-ready TypeScript types

### services/stockroom (Cloudflare SaaS)

```bash
cd services/stockroom
npm install
npm run deploy
```

Production deployment: `https://stockroom-sales.meenathemes.workers.dev/mcp`

Features:
- OAuth 2.0 authentication (Better Auth)
- Company/user/role RBAC
- D1 database, Durable Objects, Queues, Workflows
- 15 MCP tools for sales operations
- Metered billing (Stripe)

## Screenshots

### CLAW — Web UI

The CLAW interface provides a rich, interactive experience for managing AI assistant sessions, tools, skills, and long-term memory.

**UI Layout:**
- **Left sidebar:** Sessions, Workspace (file uploads)
- **Main area:** Chat feed and composer
- **Right sidebar:** Long-term memory, Knowledge base, **Skills**, **Tools**

<div align="center">
<table>
<tr>
<td width="50%">
<strong>🔵 Main Dashboard & Chat</strong><br><br>
Central hub with real-time agent interactions, session management, and message composition.
</td>
<td width="50%">
<strong>⚙️ Right Sidebar</strong><br><br>
Memory management, knowledge base, **Skills library** (workflow categories), and **Tools explorer** (all 29 registered tools) displayed as organized lists with badges.
</td>
</tr>
<tr>
<td align="center">
<img src="docs/screenshots/claw-main.png" alt="CLAW Main Dashboard" width="95%">
</td>
<td align="center">
<img src="docs/screenshots/claw-tools.png" alt="CLAW Tools Explorer" width="95%">
</td>
</tr>
</table>
</div>

<div align="center">
<table>
<tr>
<td width="33%">
<strong>⚙️ Skills Library</strong><br><br>
Reusable markdown workflows: CSV analysis, PDF processing, RAG retrieval, report generation, and forecasting — displayed as categorized list in right sidebar.
</td>
<td width="33%">
<strong>🧠 Memory Management</strong><br><br>
Long-term semantic memory with pgvector. Store, recall, and manage facts across sessions in the right sidebar.
</td>
<td width="34%">
<strong>📋 Session History</strong><br><br>
Track all conversations, tool calls, approvals, and execution results with full persistence in left sidebar.
</td>
</tr>
<tr>
<td align="center">
<img src="docs/screenshots/claw-skills.png" alt="CLAW Skills" width="95%">
</td>
<td align="center">
<img src="docs/screenshots/claw-memory.png" alt="CLAW Memory" width="95%">
</td>
<td align="center">
<img src="docs/screenshots/claw-sessions.png" alt="CLAW Sessions" width="95%">
</td>
</tr>
</table>
</div>

<div align="center">
<table>
<tr>
<td width="100%">
<strong>✨ New Session Interface</strong><br><br>
Clean, minimal UI for starting fresh agent conversations with context preservation and right-sidebar navigation.
</td>
</tr>
<tr>
<td align="center">
<img src="docs/screenshots/claw-new-session.png" alt="CLAW New Session" width="70%">
</td>
</tr>
</table>
</div>

---

### Stockroom — Production SaaS (Cloudflare Workers)

Multi-tenant sales operations platform with OAuth 2.0, RBAC, D1 database, Durable Objects, and metered billing via Stripe.

> **Live at:** `https://stockroom-sales.meenathemes.workers.dev` · **Captured:** 2026-12-08

<div align="center">
<table>
<tr>
<td width="50%">
<strong>🏠 Service Root</strong><br><br>
Health check endpoint confirming Worker is live and responsive.
</td>
<td width="50%">
<strong>🔐 OAuth Dashboard</strong><br><br>
OAuth 2.1 + PKCE authentication with embedded dashboard widget for plan & usage tracking.
</td>
</tr>
<tr>
<td align="center">
<img src="docs/screenshots/home.png" alt="Stockroom Home" width="95%">
</td>
<td align="center">
<img src="docs/screenshots/dashboard.png" alt="Stockroom Dashboard" width="95%">
</td>
</tr>
</table>
</div>

<div align="center">
<table>
<tr>
<td width="33%">
<strong>📊 Dashboard Widget</strong><br><br>
Iframe-embedded MCP App showing subscription plan and usage metrics.
</td>
<td width="33%">
<strong>✅ Checkout Success</strong><br><br>
Stripe post-payment confirmation page with order details and next steps.
</td>
<td width="34%">
<strong>❌ Checkout Canceled</strong><br><br>
Payment cancellation handling with option to retry checkout.
</td>
</tr>
<tr>
<td align="center">
<img src="docs/screenshots/widget.png" alt="Dashboard Widget" width="95%">
</td>
<td align="center">
<img src="docs/screenshots/success.png" alt="Checkout Success" width="95%">
</td>
<td align="center">
<img src="docs/screenshots/cancel.png" alt="Checkout Canceled" width="95%">
</td>
</tr>
</table>
</div>

<div align="center">
<table>
<tr>
<td width="100%">
<strong>🔑 OAuth Protected Resource Metadata</strong><br><br>
MCP resource metadata endpoint listing authentication servers, bearer methods, and supported scopes.
</td>
</tr>
<tr>
<td align="center">
<img src="docs/screenshots/oauth-metadata.png" alt="OAuth Metadata" width="70%">
</td>
</tr>
</table>
</div>

---

### learn-mcp (Tutorial)

```bash
cd /mnt/workingdir/piaic_projects/learn-mcp
# Follow step-by-step tutorials
```

Step-by-step guide to building MCP servers on Cloudflare Workers.
See [learn-mcp/README.md](../learn-mcp/README.md)

---

## 🔗 Live Services & Demo Videos

### Live Deployments

| Service | URL | Status |
|---------|-----|--------|
| **Stockroom SaaS** | [stockroom-sales.meenathemes.workers.dev](https://stockroom-sales.meenathemes.workers.dev) | ✅ Live |
| **Stockroom MCP Endpoint** | [stockroom-sales.meenathemes.workers.dev/mcp](https://stockroom-sales.meenathemes.workers.dev/mcp) | ✅ Active |
| **CLAW Local** | `http://localhost:8787` | Local (after `docker compose up`) |

**📋 Status Reports:**
- [Stockroom Complete Status](STOCKROOM_STATUS.md) — Tenant seeding, permissions, dashboard, and production readiness

### Demo Videos

Watch the platform in action:

<div align="center">
<table>
<tr>
<td width="50%">
<strong>🎬 Stockroom Platform Demo</strong><br><br>
Multi-tenant SaaS walkthrough with OAuth, dashboard, and Stripe integration.
</td>
<td width="50%">
<strong>🤖 CLAW Agent Demo</strong><br><br>
AI agent interface with tools, skills, and session management.
</td>
</tr>
<tr>
<td align="center">
<a href="docs/videos/stockroom_demo.mp4">
<img src="docs/videos/stockroom_demo_thumb.jpg" alt="Stockroom Platform Demo" width="95%">
</a>
<br>
📥 Download: [stockroom_demo.mp4](docs/videos/stockroom_demo.mp4) (671 KB)
</td>
<td align="center">
<a href="docs/videos/claw_demo.mp4">
<img src="docs/videos/claw_demo_thumb.jpg" alt="CLAW Agent Demo" width="95%">
</a>
<br>
📥 Download: [claw_demo.mp4](docs/videos/claw_demo.mp4) (4.2 MB)
</td>
</tr>
</table>
</div>

<div align="center">
<table>
<tr>
<td width="100%">
<strong>🎥 CLAW Extended Demo</strong><br><br>
Full feature demonstration with all capabilities.
</td>
</tr>
<tr>
<td align="center">
<a href="docs/videos/claw_demo_take2.mp4">
<img src="docs/videos/claw_demo_take2_thumb.jpg" alt="CLAW Extended Demo" width="70%">
</a>
<br>
📥 Download: [claw_demo_take2.mp4](docs/videos/claw_demo_take2.mp4) (8.5 MB)
</td>
</tr>
</table>
</div>

### Documentation Links

| Resource | Purpose |
|----------|---------|
| [docs/getting-started.md](docs/getting-started.md) | Quick setup & first steps |
| [docs/web-ui.md](docs/web-ui.md) | Web interface guide |
| [docs/architecture.md](docs/architecture.md) | System architecture |
| [docs/api.md](docs/api.md) | HTTP API reference |
| [docs/tools-and-skills.md](docs/tools-and-skills.md) | Tool catalog & skills |
| [docs/cli.md](docs/cli.md) | CLI command reference |
| [docs/operations.md](docs/operations.md) | Configuration & operations |
| [docs/demo-video.md](docs/demo-video.md) | Video setup guide |

---

## Using CLAW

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

### Connecting MCP Desktop App to CLAW

1. Start CLAW: `docker compose up -d`
2. Launch MCP Desktop App: `cd mcp-desktop-app && npm run dev`
3. In App → Servers tab → Add:
   - **Name**: `CLAW`
   - **URL**: `http://localhost:8787/mcp`
   - Click **Connect**
4. Explore 29 tools, resources, prompts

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

### MCP Desktop App Tests

```bash
cd mcp-desktop-app
npm test                              # Frontend tests (Vitest)
cd src-tauri && cargo test            # Rust backend tests
npm run test:e2e                      # Playwright E2E tests
```

## Release Process

Automated via GitHub Actions:

```bash
git tag v0.1.0
git push origin v0.1.0
# GitHub Actions:
# 1. Builds MCP Desktop App (Linux)
# 2. Creates AppImage, DEB, RPM
# 3. Creates GitHub Release with all artifacts
```

See [GitHub Releases](https://github.com/uzmaW/myclaw/releases) for downloads.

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
  mcp_server.py        FastMCP server exposing 29 tools via MCP protocol
emailer/               Go SMTP sender for the send_email tool (stdlib only)
scripts/init-db.sql    pgvector schema
tests/                 unit tests + e2e client
tools/demo/            demo tooling: warmup, Playwright recorder, MP4 polisher
tmp/                   scratch for the demo run (raw WebM, frames, logs) — git-ignored
data/                  workspace: uploads/, outputs/

mcp-desktop-app/       Tauri + React desktop MCP client
  src/                 React frontend (App.tsx, App.css, main.tsx)
  src-tauri/           Rust backend
    src/
      main.rs          Tauri entry point
      commands.rs      Tauri IPC handlers (7 async commands)
      mcp_client.rs    MCP HTTP client (reqwest)
      types.rs         MCP protocol types
    Cargo.toml         Rust dependencies
    tauri.conf.json    Tauri configuration
  package.json         npm dependencies + scripts
  vite.config.ts       Vite bundler config
  playwright.config.ts E2E test config
  github/workflows/    CI/CD workflows (release.yml)

mcp-server-rust/       Production MCP server (Rust)
  src/
    main.rs            MCP server entry point
    tools.rs           MCP tool implementations
    semantic_search.rs pgvector integration
    auth.rs            Authentication
    tenant.rs          Multi-tenancy
  migrations/          SQL schema migrations
  build.sh             Build script

services/stockroom/    Multi-tenant SaaS MCP (Cloudflare Workers)
  src/
    mcp.ts             MCP server with 15 sales tools
    auth.ts            Better Auth integration
    db.ts              D1 database
    durable.ts         Durable Objects
    ui.ts              MCP Apps widgets
    semantic-search.ts Vector search
  wrangler.jsonc       Cloudflare Workers config

learn-mcp/             MCP tutorial (Cloudflare Workers)
  step-*/              Step-by-step tutorials
  step-03/             Resources & Prompts (implemented)
  ...
  step-21/             Capstone project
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

### MCP Desktop App

* **Build fails: `Package gdk-3.0 was not found`** — Install GTK: `sudo apt install libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev patchelf`
* **AppImage doesn't run** — Use `xvfb-run -a ./AppImage` for headless CI
* **Can't connect to server** — Ensure server is running, URL includes `/mcp`, check CORS

## Security notes

* Tools resolve paths against `data/` and reject anything that escapes the workspace.
* `run_shell` has a small destructive-command denylist, runs with a scrubbed environment, a
  timeout, and always requires approval unless `CLAW_AUTO_APPROVE=1`.
* Long-term memory is written only by the `remember()` tool (never automatically scraped), the
  system prompt forbids storing secrets, and every entry can be deleted from `/memory` (CLI) or
  the web memory panel.
* Everything is local: no outbound calls except to services on this machine.
* **MCP Desktop App**: Rust memory safety, Tauri security sandbox (no Node.js), CSP, Bearer token support
* **Stockroom**: OAuth 2.0, RBAC, row-level security, tenant isolation, rate limiting

## CI/CD

| Pipeline | Trigger | Artifacts |
|----------|---------|-----------|
| Release | Tag push (`v*`) | AppImage, DEB, RPM |
| Tests | PR/Push | Test results, coverage |

## License

MIT