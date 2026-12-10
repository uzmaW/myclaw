# CLAW MCP App — Usage Guide

CLAW exposes itself in two ways depending on how you open it:

| Mode | Entry point | Who uses it |
|---|---|---|
| **MCP Apps host** | `ui://claw/app` resource via `/mcp` | Claude Desktop (Apps-capable), any MCP client |
| **Plain browser** | `http://localhost:8787/mcp-app` | Any web browser, no MCP client needed |

Both modes run the same UI code (`claw/mcp_ui/`). The difference is how they talk to the agent:
- In an MCP host the UI calls tools directly through the host bridge (`App.callServerTool`).
- In a plain browser it falls back to the streaming `/api/chat` REST endpoint.

---

## Mode 1 — MCP Apps host (Claude Desktop, etc.)

### What happens

1. Claude connects to CLAW's MCP server at `/mcp`.
2. Claude sees the `open_claw_app` tool and the `ui://claw/app` resource.
3. When the tool is called (or the user asks for the workspace UI), the host renders the `ui://claw/app` resource inside an iframe.
4. The iframe talks back to the host via `postMessage` using the vendored `ext-apps.js` SDK.
5. Tool calls (`ask_claw`, `list_files`, `rag_search`, etc.) go through the host to CLAW's MCP server — no direct HTTP from the browser.

### Setup — local (no auth)

This is the simplest path. No token required, runs fully on-machine.

**Step 1 — Start the CLAW stack**

```bash
cd /mnt/workingdir/piaic_projects/claw
docker compose up -d
```

Claw is now at `http://localhost:8787` and the MCP endpoint is at `http://localhost:8787/mcp`.

**Step 2 — Configure Claude Desktop**

Edit `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) or
`%APPDATA%\Claude\claude_desktop_config.json` (Windows):

```json
{
  "mcpServers": {
    "claw": {
      "url": "http://localhost:8787/mcp"
    }
  }
}
```

Restart Claude Desktop.

**Step 3 — Verify**

In Claude, type:
```
What tools does Claw have?
```
Claude will list the tools. Then:
```
Open the Claw workspace app.
```
Claude calls `open_claw_app`, the MCP Apps iframe renders, and you get the interactive UI panel.

---

### Setup — remote with OAuth (production)

The live stack is already configured for OAuth via the Cloudflare auth Worker:

```
Auth issuer:   https://claw-auth.meenathemes.workers.dev/api/auth
Identity URL:  https://claw-auth.meenathemes.workers.dev/identity
Public URL:    https://c759c002278619.app.lhr.life
Required scope: mcp:tools
```

These are set in `.env` as `CLAW_MCP_AUTH_ISSUER`, `CLAW_MCP_IDENTITY_URL`, and `CLAW_MCP_PUBLIC_URL`.

**Configure Claude Desktop for the remote server:**

```json
{
  "mcpServers": {
    "claw": {
      "url": "https://c759c002278619.app.lhr.life/mcp"
    }
  }
}
```

Claude will trigger the OAuth flow automatically. It will open a browser window to the auth Worker where you log in; the resulting token is stored by Claude and sent as `Authorization: Bearer <token>` on every request.

The token is verified by `RemoteIdentityVerifier` in `claw/mcp_auth.py`, which calls
the identity endpoint and checks for the `mcp:tools` scope before admitting the request.

---

### Setup — static token (dev / CI)

If you don't want OAuth, set a static token in `.env`:

```bash
CLAW_MCP_TOKEN=my-dev-token
CLAW_MCP_TENANT=default
# Leave CLAW_MCP_AUTH_ISSUER empty
```

Then in Claude Desktop:

```json
{
  "mcpServers": {
    "claw": {
      "url": "http://localhost:8787/mcp",
      "headers": {
        "Authorization": "Bearer my-dev-token"
      }
    }
  }
}
```

---

### Available MCP tools

Once connected, all of these are callable by the host:

| Tool | What it does |
|---|---|
| `ask_claw` | Full agent loop — multi-step planning, all tools, grounded answer |
| `open_claw_app` | Opens the MCP App UI in the host |
| `claw_identity` | Shows your authenticated tenant/user/scopes |
| `read_file` / `write_file` / `list_files` | Workspace file I/O |
| `profile_csv` / `query_data` / `make_chart` | CSV analysis via DuckDB |
| `read_pdf` / `pdf_tables` | PDF extraction |
| `rag_ingest` / `rag_search` / `rag_forget` / `rag_documents` | Vector knowledge base |
| `remember` / `recall_memory` / `forget_memory` | Long-term semantic memory |
| `run_python` | Execute Python in the workspace sandbox |
| `run_shell` ⚠️ | Shell commands (requires approval unless `auto_approve=true`) |
| `forecast_series` | Time-series projection with backtesting |
| `send_email` | Send email via the local Go SMTP sender |
| `delegate` | Spin up a specialist sub-agent |

Tools marked `destructiveHint: true` will trigger an elicitation dialog in the host
before executing.

---

### Available MCP resources

| URI | Contents |
|---|---|
| `ui://claw/app` | The MCP App HTML (opens as an iframe in the host) |
| `claw://workspace` | JSON inventory of all workspace files |
| `claw://workspace/{path}` | Read any text file by relative path |
| `claw://sessions/{id}` | Full transcript of a session in OpenAI format |
| `claw://skills` | Catalog of installed skills |
| `claw://skills/{name}` | Full markdown body of one skill |

---

### Available MCP prompts

| Prompt | Purpose |
|---|---|
| `summarize-workspace` | Inventory + summarise the workspace |
| `analyze-csv` | Profile a CSV and answer a question |
| `grounded-answer` | Answer from the knowledge base with citations |
| `ask-claw` | Pass any request through the full agent loop |

---

## Mode 2 — Plain browser (`/mcp-app`)

No MCP client needed. The page talks to CLAW's HTTP API directly.

### How to open it

With the Docker stack running:

```
http://localhost:8787/mcp-app
```

The page loads the full self-contained MCP App HTML (312 KB, all vendored — no CDN).
It detects that `window.parent === window` (not inside a host iframe) and switches to
standalone mode, talking to `/api/chat` via NDJSON streaming.

### What you can do

- Type a message and press **Send** — goes to `/api/chat`, streams the agent response token by token.
- Quick-action buttons: **Files**, **Documents**, **Sessions**, **Identity** — these send canned prompts via `/api/chat` (standalone mode does not call tools directly).
- Session continuity — the session ID is tracked in JS state; each message in the same browser tab continues the same CLAW session.
- Dark/light theme follows the OS preference via CSS `color-scheme`.

### Approval gates in browser mode

Privileged tools (`run_shell`, `delete_file`, `rag_forget`) pause the agent and emit an `approval_request` event. The app shows a banner:

```
Approve run_shell in the main Claw UI, then retry.
```

To approve, open the main web UI at `http://localhost:8787` and use the approval panel there, or POST directly:

```bash
curl -X POST http://localhost:8787/api/approvals/<approval_id> \
  -H "Content-Type: application/json" \
  -d '{"approve": true}'
```

---

## Comparison: MCP host vs. browser

| | MCP Apps host | Plain browser |
|---|---|---|
| Agent calls | Via host → MCP server | Via `/api/chat` stream |
| Tool visibility | All tools individually callable by host | Only via `ask_claw` |
| Session auth | OAuth / JWT / static token | Same origin, no extra auth |
| Approval flow | Elicitation dialog in host | Manual via main web UI |
| Works offline | Yes (local stack) | Yes (local stack) |
| Requires Claude Desktop | Yes | No |

---

## Troubleshooting

**"Bridge unavailable" in the browser**
The `ext-apps.js` SDK failed to load. Check the browser console. Likely cause: the page
was opened as a plain `file://` URL instead of from the server. Use `http://localhost:8787/mcp-app`.

**MCP server not found in Claude Desktop**
Run `curl http://localhost:8787/mcp` — if it returns JSON the server is up. If not,
run `docker compose ps` and check the `claw` container is healthy.

**"Unauthorized" on tool calls**
Either `CLAW_MCP_TOKEN` is not set (for static-token mode) or the OAuth token has expired.
Check `CLAW_MCP_AUTH_ISSUER` / `CLAW_MCP_TOKEN` in `.env` and restart: `docker compose restart claw`.

**Agent is slow on first turn**
Normal for the local CPU stack. The system prompt + tool schemas are ~3,300 tokens and
take 2–3 minutes to prefill on the i7-10510U. Follow-up turns are seconds (prefix cache).

**`ask_claw` returns "Claw returned no answer"**
The LLM container is not healthy. Check: `docker compose logs llm --tail 30`.
