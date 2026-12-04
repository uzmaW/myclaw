# HTTP API

Base URL: `http://localhost:8787`. All endpoints are local-only, unauthenticated (bind it to
`127.0.0.1` if you don't want LAN access). JSON in, JSON out — except `POST /api/chat`, which
streams **NDJSON**.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/` | the single-file web UI (`claw/web/static/index.html`) |
| `GET` | `/mcp-app` | standalone browser preview of the separate MCP Apps UI |
| `GET` | `/api/status` | health + counts: model, llm/embed/database booleans, memories, documents, chunks, workspace, `supported_types`, `max_steps` |
| `GET` | `/api/sessions` | list sessions (newest first: id, title, message count, timestamps) |
| `POST` | `/api/sessions` | create a session (`{"title": "…"}`) |
| `DELETE` | `/api/sessions/{id}` | delete a session and its messages |
| `GET` | `/api/sessions/{id}/messages` | full history in OpenAI-ish shape (`role`, `content`, `tool_calls`, `tool_call_id`, `name`) |
| `POST` | `/api/chat` | **run the agent**, NDJSON stream (below) |
| `POST` | `/api/approvals/{approval_id}` | resolve a pending approval: `{"approve": true}` |
| `POST` | `/api/upload` | multipart `files[]`; `ingest=true` (default) also vectorises supported files |
| `GET` | `/api/files` | workspace files: path, size, suffix, `ingested` flag (max 300) |
| `GET` | `/api/documents` | knowledge-base documents + chunk counts |
| `DELETE` | `/api/documents/{id}` | remove a document and its chunks |
| `GET` | `/api/memories` | long-term memory entries |
| `POST` | `/api/memories` | add one: `{"content": "…", "kind": "fact"}` (embedding computed) |
| `DELETE` | `/api/memories/{id}` | forget one |
| `GET` | `/api/skills` | name, description, triggers, always-on flag |
| `GET` | `/api/tools` | name, risk (`safe` / `privileged`), description |
| `POST` | `/mcp` | Streamable HTTP MCP endpoint: registry tools, `ask_claw`, `claw_identity`, `open_claw_app` |

## MCP server

`/mcp` is a Streamable HTTP MCP endpoint. By default it is unauthenticated for local use.
For remote MCP clients, configure OAuth against the Cloudflare auth Worker:

```bash
CLAW_MCP_AUTH_ISSUER=https://claw-auth.meenathemes.workers.dev/api/auth
CLAW_MCP_IDENTITY_URL=https://claw-auth.meenathemes.workers.dev/identity
CLAW_MCP_PUBLIC_URL=https://claw.example.com
CLAW_MCP_REQUIRED_SCOPE=mcp:tools
```

`/mcp` then serves RFC 9728 protected-resource metadata at
`/.well-known/oauth-protected-resource/mcp` and advertises the Worker as its
authorization server. Tokens are verified by the Worker’s `/identity` endpoint;
the returned user, company, role, client, scopes, and expiry become the caller’s
trusted MCP identity. The raw bearer token is never forwarded to Claw tools or
upstream services. Membership and role are re-checked by the Worker on every call.

The Worker must issue tokens for the public Claw resource. Set its
`MCP_RESOURCE_URL` to the same public URL as `CLAW_MCP_PUBLIC_URL` plus `/mcp`.
Clients can use CIMD (preferred) or DCR; the Worker also supports SSO once an IdP
is configured. Set `CLAW_MCP_TOKEN`/`CLAW_MCP_TENANT` only for the local static-token
fallback. The token’s identity is available through the `claw_identity` tool.

Tenant data is isolated by forced Postgres RLS and by separate
`data/tenants/<tenant>/` workspaces; existing data belongs to `default`.
The endpoint exposes every registered tool with the same names and schemas as
`/api/tools`, plus `ask_claw`, which runs the full agent loop.

### MCP Apps UI

The separate MCP Apps layer is exposed by:

- `open_claw_app` — a model-visible entry tool whose `_meta.ui.resourceUri` is
  `ui://claw/app`.
- `ui://claw/app` — a `text/html;profile=mcp-app` resource containing the offline,
  self-contained app bundle. It uses the vendored `@modelcontextprotocol/ext-apps`
  bridge and calls `ask_claw`, `list_files`, `rag_documents`, `list_sessions`, and
  `claw_identity` through the host.
- `/mcp-app` — the same HTML outside an MCP host, with a standalone `/api/chat`
  fallback. The existing `/` UI is unchanged.

The resource needs no CDN or other outbound asset request. Hosts that do not support
MCP Apps can still use the entry tool's text result or the normal MCP tools.

Privileged tools request approval through MCP elicitation; clients that cannot elicit
can use `ask_claw` with `auto_approve` when the user has authorised it.

Tool results are designed for both models and UIs:

- `content` carries the human-readable output.
- `structuredContent` is `{ok, output, data?}` for direct tools and
  `{ok, text, session_id?, steps?, error?}` for `ask_claw`.
- Every tool declares an `outputSchema` matching its structured result, so clients can
  validate responses and render typed results.
- Annotations mark read-only, destructive, idempotent, and open-world tools; see
  `READ_ONLY_TOOLS`, `DESTRUCTIVE_TOOLS`, and `OPEN_WORLD_TOOLS` in
  `claw/mcp_server.py`.

### Resources

| URI | Contents |
|---|---|
| `claw://workspace` | JSON inventory of workspace files |
| `claw://workspace/{path*}` | a text file from the workspace, with its MIME type |
| `claw://sessions/{session_id}` | one chat transcript as JSON |
| `claw://skills` | markdown catalog of installed skills |
| `claw://skills/{name}` | one full skill workflow |
| `ui://claw/app` | self-contained MCP Apps HTML workspace |

### Prompts

| Name | Arguments | Purpose |
|---|---|---|
| `summarize-workspace` | `focus?` | inventory and summarise the workspace |
| `analyze-csv` | `path`, `question?` | profile a CSV and answer a grounded question |
| `grounded-answer` | `question` | answer from the knowledge base with chunk citations |
| `ask-claw` | `message` | route a request through the full agent loop |

## `POST /api/chat`

```jsonc
{
  "message": "profile sales_q1_q2_2026.csv and give me revenue by region",
  "session_id": 12,        // optional — omit to start a new session
  "auto_approve": false     // optional — skip privileged-tool dialogs for this run
}
```

Response: `Content-Type: application/x-ndjson`, one JSON object per line, terminated by the
connection closing after `done`.

```bash
curl -sN http://localhost:8787/api/chat \
  -H 'content-type: application/json' \
  -d '{"message":"list files"}' | head -20
```

### Event types

| `type` | Fields | When |
|---|---|---|
| `start` | `session_id`, `run_id`, `memories[]` | run begins; shows which facts were recalled |
| `token` | `text`, `step` | one streamed token of the assistant text |
| `assistant_partial` | `text`, `tool_calls[]`, `step` | model produced tool calls for this step |
| `tool_start` | `tool`, `arguments`, `step`, `run_id` | a tool is about to run |
| `approval_request` | `id`, `tool`, `arguments` | privileged tool paused — POST to `/api/approvals/{id}` |
| `tool_result` | `tool`, `ok`, `output`, `duration_ms`, `step` | tool finished (`ok=false` ⇒ error text) |
| `assistant` | `text`, `step`, `usage` | final answer for this turn (also persisted) |
| `done` | `session_id`, `text`, `steps` | run complete — last event before close |
| `error` | `message` | model/agent failure; stream then closes |
| `diagnostic` | `message` | non-fatal (e.g. memory recall failed) |

Minimal subscriber:

```python
import json, requests

with requests.post("http://localhost:8787/api/chat",
                   json={"message": "profile sales.csv"}, stream=True) as r:
    for line in r.iter_lines():
        if not line:
            continue
        ev = json.loads(line)
        t = ev.get("type")
        if t == "tool_start":
            print("→", ev["tool"], ev["arguments"])
        elif t == "tool_result":
            print("  ", "ok" if ev["ok"] else "FAILED", ev["output"][:200])
        elif t == "token":
            print(ev["text"], end="", flush=True)
        elif t in {"assistant", "done"}:
            print("\n" + ev["text"])
```

Or use the packaged client: `python3 tests/e2e_chat.py "…" [--answer-requests allow|deny]`.

## Approvals in detail

1. Model calls a `privileged` tool → agent emits `approval_request` with `id`.
2. `POST /api/approvals/{id}` `{"approve": true|false}` resolves the future.
3. No request within `CLAW_APPROVAL_TIMEOUT` (90 s) ⇒ treated as **deny**.
4. Unknown/expired id ⇒ `404 {"detail": "approval request not found"}`.

## Errors

`error` events carry a message and the stream ends. Non-streaming endpoints raise standard
FastAPI HTTP errors (`404` for a missing session/approval id).
