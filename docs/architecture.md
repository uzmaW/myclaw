# Architecture

## System overview

```
                      browser (http://localhost:8787)
                              │  GET /  →  claw/web/static/index.html
                              │  POST /api/chat  →  NDJSON stream
                              ▼
┌──────────── docker compose ────────────────────────────────────────────────┐
│  claw  (FastAPI, port 8787)                                                │
│    web/app.py     HTTP + streaming, uploads, approvals                     │
│    core/agent.py  the agent loop, system prompt, event fan-out            │
│    core/session.py  session/message persistence (OpenAI-format history)   │
│    core/memory.py   semantic memory recall + workspace inventory          │
│    core/skills.py   markdown skill loader / trigger matcher               │
│    tools/*          20 registered tools, sandboxed under data/            │
│         │                                                                  │
│         ├──── POST /v1/chat/completions ──► llm        (llama.cpp :8085)  │
│         │                                          Jan-v3.5-4B-Q4_K_XL    │
│         ├──── POST /v1/embeddings ────────► llm-embed  (llama.cpp :8086)  │
│         │                                          sentence-transformer-mini
│         └──── psycopg3 ──────────────────► db         (pgvector :5436)    │
│                                                             sessions,     │
│                                                             messages,     │
│                                                             memories,     │
│                                                             documents/    │
│                                                             chunks,       │
│                                                             tool_events   │
└────────────────────────────────────────────────────────────────────────────┘
        ./data → /workspace/data   (uploads/, outputs/ — bind mount, both directions)
```

One process serves everything; there is no queue, no cache layer and no third-party API.
Every outbound call stays on this machine.

## Services

| Service | Image / role | Host port | Notes |
|---|---|---|---|
| `claw` | app container (FastAPI + rich CLI) | **8787** | source bind-mounted `./claw:/app/claw`, `./data:/workspace/data` |
| `claw-llm` | llama.cpp server, chat GGUF | **8085** | `--ctx-size 12288 --threads 6 --jinja --no-webui`; prefix cache on |
| `claw-llm-embed` | llama.cpp server, embeddings | **8086** | 384-dim, `n_ctx_train=512` ⇒ chunk cap 800 chars |
| `claw-db` | `pgvector/pg:pg16` | **5436** | schema from `scripts/init-db.sql` |

Health: `docker compose ps`, or `GET /api/status` which probes llm/embed/db in one call.

## Request lifecycle

1. **HTTP** — `POST /api/chat` with `{message, session_id?, auto_approve}`. The response is an
   `application/x-ndjson` stream; a worker task runs the agent and pushes events onto a queue.
2. **Session** — a session row is created/updated, the user message is persisted.
3. **Grounding** — `core/memory.py` embeds the request and retrieves the top-k memories;
   `core/skills.py` picks skills whose trigger words match the message (plus always-on
   `tool-discipline`).
4. **System prompt** — `SYSTEM_TEMPLATE` is assembled: operating rules → today's date → workspace
   file inventory → recent outputs → recalled memory → active skills.
5. **Model call** — system prompt + last `CLAW_HISTORY_MESSAGES` messages + the 20 tool JSON
   schemas go to llama.cpp; tokens stream back as `token` events.
6. **Tool round** — if the completion contains `tool_calls`, each one is dispatched through
   `tools/base.call_tool`: path resolution against `data/`, risk check, execution, output
   truncation to `CLAW_TOOL_OUTPUT_LIMIT`, result persisted as a `tool` message.
7. **Approval** — a `privileged` tool pauses on `approval_request` until
   `POST /api/approvals/{id}` (or `auto_approve`/timeout ⇒ deny). A denial is reported back to
   the model as `The user denied this action`.
8. **Repeat** — loop 5–7 until the model answers without tool calls, or `CLAW_MAX_STEPS`
   (default 8) is reached, after which a summarising call produces the final answer.
9. **Finish** — `assistant` + `done` events; both ends close the stream.

## System prompt anatomy

```
You are Claw — a local-first AI agent …
## Operating rules      9 rules: inspect first, no mental arithmetic, prefer purpose-built
                        tools, workspace paths, markdown answers, stop when done, honest
                        about failures, remember() is the only way to persist, approvals
## Today                Wednesday, 30 September 2026
## Files in workspace   inventory of uploads/ and outputs/
## Recent outputs       last files written (charts, reports)
## Long-term memory     the top-k recalled facts for this request
## Active skills        rendered markdown of the selected skills
```

Measured size: ~970 tokens of prompt + ~2 400 tokens of tool schemas = **~3 300 tokens on step
one**, which is why the first turn of a cold session costs minutes. llama.cpp's **prefix cache**
then serves every later step with a ~50-token delta (see [operations.md](operations.md)).

Anything that changes early in that prompt — files, memories, skills, the date — invalidates the
cache prefix and forces a full reprocess.

## The three-tier stack

| Tier | Here |
|---|---|
| **Tools** | 29 tools under `claw/tools/` — files, data (pandas/DuckDB/matplotlib), forecasting, PDF, exec, RAG, memory, mail, sub-agent delegation. Each is a decorated function with a JSON schema; `tools/base.tool_schemas()` feeds the model. |
| **Skills** | `claw/skills/*.md` — front-matter (`name`, `description`, `triggers`, `always`) + a markdown workflow. Selected per message and injected into the prompt. |
| **Claw** | the agent loop in `core/agent.py` + persistence in `core/session.py` + the HTTP/CLI shells. |

## Persistence (`scripts/init-db.sql`)

| Table | Holds |
|---|---|
| `sessions` | id, tenant_id, title, created/updated timestamps |
| `messages` | tenant_id, role (`system/user/assistant/tool`), content, `tool_calls` JSONB, `tool_call_id`, name |
| `memories` | tenant_id, kind, content, `vector(384)` embedding, hits, last used (HNSW index) |
| `documents` | one row per ingested file (tenant_id + path unique, status, meta) |
| `chunks` | tenant_id, chunk text + `vector(384)` embedding per document |
| `tool_events` | tenant_id, audit log: tool, arguments, result, ok, duration_ms, run_id |
| `kv` | small key/value store, keyed by tenant_id + key |

Tenant-scoped tables have forced row-level security. The application connects as the
non-superuser `claw_app` role and sets `app.tenant_id` at connection startup; policies use both
`USING` and `WITH CHECK`, so missing or mismatched tenant context fails closed. Existing
single-tenant rows are assigned to `default`.

History sent to the model is rebuilt from `messages` in OpenAI format (`_to_openai`), limited to
`CLAW_HISTORY_MESSAGES`.

## Sandbox & trust boundaries

* Every tool path is resolved inside `data/` (`tools/base.resolve`); `..`, absolute paths outside
  the workspace and symlink escapes are rejected. Non-default MCP tenants use
  `data/tenants/<tenant>/`; the `tenants` directory is reserved from the default workspace.
* The tenant comes from the verified MCP token, never from a tool argument. Agent runs,
  sub-agents, resources and tool calls carry the same request-scoped tenant context.
* `run_shell` uses a destructive-command denylist, a scrubbed environment and a timeout, and is
  always `privileged`.
* `run_python` executes an ephemeral snippet in the workspace with its own timeout.
* Memory is written only by the `remember` tool; the system prompt forbids storing secrets.
* The browser is untrusted input: approvals are per-id futures with a 90 s timeout.

## Scaling notes

The design assumes one user on one box. Horizontal scale would mean: a shared job queue in
front of `agent.run`, pgvector on its own instance, and one llama.cpp instance per warm prefix
cache — none of which is needed for a single operator.
