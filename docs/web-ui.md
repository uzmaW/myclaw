# The web interface

**Address: <http://localhost:8787>** (also `http://127.0.0.1:8787`; from another machine on the
LAN use the host's IP — the server binds `0.0.0.0`).

Inside the compose network the app is `http://claw:8787`. Change the port with `CLAW_PORT` in
`.env` and restart `docker compose up -d`.

It is a single self-contained file: `claw/web/static/index.html` (no build step, no CDN, no
external fonts) served by FastAPI at `/`.

## Separate MCP Apps UI

`GET /mcp-app` serves the independent MCP Apps workspace in `claw/mcp_ui/`. It does not replace
this interface. In an MCP Apps host, call `open_claw_app` and the host reads `ui://claw/app`;
the app uses the vendored MCP Apps bridge to call `ask_claw` and workspace tools. In a plain
browser, `/mcp-app` uses the same `/api/chat` NDJSON stream as this interface. Both interfaces
can run at the same time.

## Layout

```
┌ header ────────────────────────────────────────────────────────────────────┐
│ CLAW │ model: Jan-v3.5-4B-Q4_K_XL │ ●llm ●embed ●postgres │ 2 docs · 5     │
│      │                                       chunks │ [ auto-approve ─ ]   │
├───────────────┬──────────────────────────────────────┬──────────────────────┤
│ Sessions      │  conversation feed                   │ Long-term memory     │
│  + new        │  (assistant bubbles, tool cards,     │  + add               │
│ Workspace     │   streaming tokens, markdown)        │ Knowledge base       │
│  [upload]     │                                      │  (documents+chunks)  │
│  file list    │  ┌─────────────────────┐             │ Skills               │
│               │  │ Ask Claw about your │  [Send]     │ Tools                │
│               │  └─────────────────────┘             │                      │
│               │  enter sends · shift+enter = newline │                      │
└───────────────┴──────────────────────────────────────┴──────────────────────┘
```

### Header

| Element | Meaning |
|---|---|
| `model:` chip | chat model currently configured (`CLAW_MODEL`) |
| `●llm ●embed ●postgres` | live service health from `GET /api/status`; amber = down |
| stats chip | documents / chunks counts |
| **auto-approve** switch | per-browser toggle: when on, privileged tools skip the dialog for that chat run |

### Left sidebar

* **Sessions** — every past conversation, newest first. `+ new` starts a blank one; clicking a
  row loads it (`GET /api/sessions`, `GET /api/sessions/{id}/messages`).
* **Workspace** — `data/uploads` and `data/outputs`. `upload` accepts multiple files
  (`POST /api/upload`); supported types are auto-ingested into the vector store.

### Centre feed

* User messages, assistant answers (markdown: headings, lists, tables, inline code), and
  **tool cards** — one per tool call, showing the tool name, arguments and truncated output.
* Everything arrives over one `POST /api/chat` NDJSON stream; tokens are appended live to the
  streaming bubble, then the final bubble replaces it (see [api.md](api.md) for the protocol).
* Keybindings: **Enter** sends, **Shift+Enter** inserts a newline.

### Right sidebar

| Panel | Backed by | Actions |
|---|---|---|
| Long-term memory | `GET/POST/DELETE /api/memories` | `+ add`, delete per row |
| Knowledge base | `GET /api/documents` | document, kind, status, chunk count; delete per row |
| Skills | `GET /api/skills` | name, description, trigger words |
| Tools | `GET /api/tools` | name, risk level (`safe` / `privileged`) |

## Approvals

Privileged tools (`run_shell`, `delete_file`, `rag_forget`) never execute silently. The model
emits an `approval_request` event and the UI blocks with a dialog:

```
┌ Approval required ────────────────────────────┐
│ [run_shell]                                   │
│ { "cmd": "uname -a" }                         │
│              [ Deny ]  [ Allow once ]         │
└───────────────────────────────────────────────┘
```

* **Allow once** → `POST /api/approvals/{id}` with `{"approve": true}` → the tool runs.
* **Deny** → the model is told *"The user denied this action"* and picks another approach.
* Timeout after `CLAW_APPROVAL_TIMEOUT` (90 s) is treated as a denial.

Turn on **auto-approve** in the header if you are working in a sandbox and don't want the
dialog (`CLAW_AUTO_APPROVE=1` does the same server-side).

## Typical session

1. Upload `sales_q1_q2_2026.csv` → chip in the header shows 1 document, N chunks.
2. Ask *"profile the CSV and give me total revenue by region"* → tool cards for `list_files`,
   `profile_csv`, `query_data`, then the answer with numbers.
3. Ask *"what does the handbook say about tool approvals?"* → `rag_search` card, cited text.
4. Ask *"run `uname -a` and tell me the kernel version"* → approval dialog → Allow → `run_shell`
   card → answer.
5. Ask *"chart total revenue by region"* → `make_chart` card; the PNG appears under
   **Workspace** as `outputs/…png`.
6. Ask *"remember that our top region is South"* → the fact appears in **Long-term memory** and
   is recalled automatically in later sessions.

## Troubleshooting the UI

* **Empty header chips** — the backend can't be reached; check `docker compose ps` and the port.
* **Messages appear but no streaming** — the model is on its cold first turn (~2–4 min);
  the tool card and answer arrive when generation finishes.
* **Approval dialog doesn't appear** — the toggle may be on, or the server runs with
  `CLAW_AUTO_APPROVE=1`.
* **Upload says "not supported"** — `GET /api/status` → `supported_types` lists the accepted
  extensions (`.csv .tsv .xlsx .parquet .pdf .md .txt .json …`).
* Devtools `curl` check: `curl -s http://localhost:8787/api/status`.
