# Operations: configuration, performance, tests

## Configuration

Every setting is an environment variable with the `CLAW_` prefix; put overrides in `.env`
(read by pydantic-settings) or in `docker-compose.yml`.

### Inference

| Variable | Default | Notes |
|---|---|---|
| `CLAW_MODEL_DIR` | — | host folder with GGUF models, mounted read-only |
| `CLAW_MODEL` | `Jan-v3.5-4B-Q4_K_XL` | chat model sub-folder (3.0 GB, tool calls via `--jinja`) |
| `CLAW_EMBED_MODEL` | `sentence-transformer-mini` | 384-dim embeddings |
| `CLAW_LLM_CTX` | `12288` | llama.cpp context; ≥ 4 000 for prompt + 20 tool schemas, and enough for a full 14-message turn (~6.3k) once tool results pile up |
| `CLAW_LLM_THREADS` | `6` | measured best on i7-10510U (6 > 4 > 8) |
| `CLAW_LLM_EXTRA_ARGS` | `--jinja --no-webui` | `--jinja` = native OpenAI-style `tool_calls` |
| `CLAW_TEMPERATURE` | `0.3` | |
| `CLAW_MAX_TOKENS` | `2048` | per completion |
| `CLAW_LLM_TIMEOUT` / `CLAW_EMBED_TIMEOUT` | `900` / `60` | seconds; CPU prompt prefill can need 5 min for a long turn |

### Mail

| Variable | Default | Notes |
|---|---|---|
| `CLAW_SMTP_HOST` / `CLAW_SMTP_PORT` | `host.docker.internal` / `25` | SMTP server the Go sender talks to |
| `CLAW_SMTP_USER` / `CLAW_SMTP_PASS` | — | leave empty for an open relay (local testing) |
| `CLAW_SMTP_FROM` | — | envelope + `From:` sender; falls back to the SMTP user |
| `CLAW_SMTP_SENDER_BIN` | `/app/bin/claw-email-sender` | Go binary built from `emailer/` and mounted at `./bin` |

### Agent

| Variable | Default | Notes |
|---|---|---|
| `CLAW_MAX_STEPS` | `8` | tool rounds per user turn; after it, a summarising call answers |
| `CLAW_HISTORY_MESSAGES` | `14` | recent messages replayed to the model |
| `CLAW_SUBAGENT_MAX_STEPS` | `8` | ceiling on a sub-agent's tool rounds; the lower of this and the specialist's own `max_steps` wins |
| `CLAW_SUBAGENT_HISTORY_MESSAGES` | `12` | ceiling on a sub-agent's replayed history; same lower-of rule |
| `CLAW_AUTO_APPROVE` | `0` | `1` skips privileged-tool prompts (sandbox only) |
| `CLAW_APPROVAL_TIMEOUT` | `90` | seconds before an unanswered dialog counts as *deny* |
| `CLAW_TOOL_OUTPUT_LIMIT` | `6000` | chars of tool output handed back to the model |
| `CLAW_PYTHON_TIMEOUT` / `CLAW_SHELL_TIMEOUT` | `30` / `60` | seconds |
| `CLAW_DEBUG` | `0` | `1` puts the Python traceback into tool failures (dev only) |

### RAG & storage

| Variable | Default | Notes |
|---|---|---|
| `CLAW_CHUNK_SIZE` / `CLAW_CHUNK_OVERLAP` | `800` / `120` | capped by the embedding model's 512-token window |
| `CLAW_EMBED_MAX_CHARS` | `1000` | hard cap per embedded chunk |
| `CLAW_RAG_TOP_K` | `6` | passages returned by `rag_search` |
| `CLAW_RAG_MIN_SCORE` | `0.25` | minimum cosine similarity; below this, `rag_search` returns `abstained: true` |
| `CLAW_EMBED_DIM` | `384` | must match the embedding model |
| `CLAW_DB_URL` | `postgresql://claw_app:claw@localhost:5436/claw` | |
| `CLAW_WORKSPACE` | `/workspace/data` | in-container path of `./data` |

### Tenancy and the database connector

Fresh databases include `scripts/migrations/007-tenancy.sql` through `scripts/init-db.sql`.
For an existing database, apply it once as the administrative `claw` user:

```bash
docker compose exec -T db psql -U claw -d claw < scripts/migrations/007-tenancy.sql
```

The application uses `claw_app` (not the Docker superuser `claw`) because superusers bypass RLS.
The local development password is `claw`; change it and `CLAW_DB_URL` for any shared deployment.
The migration is idempotent and adds tenant columns, per-tenant path/KV uniqueness, forced RLS,
and least-privilege grants.

### MCP OAuth

The auth Worker lives in the repository root (`src/`, `migrations/`, `wrangler.jsonc`).
It is deployed as `claw-auth` and uses the D1 database `stockroom-auth`.

```bash
npx wrangler secret put BETTER_AUTH_SECRET
npx wrangler deploy
npx wrangler d1 migrations apply AUTH_DB --remote
npx wrangler deploy --var MCP_RESOURCE_URL:https://<claw-public-host>/mcp
```

`MCP_RESOURCE_URL` is applied per deployment; repeat the `--var` flag on every
production deploy or the Worker falls back to its own `/mcp` resource.

The first deploy provisions the `stockroom-auth` D1 database. Apply migrations
after provisioning; for later schema changes, run the migration before deploying.

For local development:

```bash
npx wrangler dev --port 8799 --var MCP_RESOURCE_URL:http://localhost:8787/mcp
```

Then configure the Python MCP resource server:

```bash
CLAW_MCP_AUTH_ISSUER=http://localhost:8799/api/auth
CLAW_MCP_IDENTITY_URL=http://localhost:8799/identity
CLAW_MCP_PUBLIC_URL=http://localhost:8787
```

Production uses the same variables with the deployed Worker issuer and public
Claw URL. The Worker re-checks membership and role on every `/identity` call, and
the bearer token is not passed through to tools. CIMD is preferred; DCR remains
available as a compatibility fallback. SSO schema is installed but providers are
disabled until an IdP is configured.

`CLAW_MCP_TOKEN` remains available only as a local static-token fallback;
`CLAW_MCP_TENANT` assigns that token's tenant. Non-default tenants have separate
workspaces under `data/tenants/`.

Run the optional cross-tenant matrix against an isolated, migrated database:

```bash
CLAW_TEST_DB_URL=postgresql://claw_app:claw@localhost:5436/claw   python -m pytest -q tests/test_tenancy.py
```

## Stockroom sales service

Stockroom is a standalone Cloudflare Worker with its own D1/KV/Queues/Workflow
resources and its own OAuth audience:

| URL | Purpose |
|---|---|
| `https://stockroom-sales.meenathemes.workers.dev` | Stockroom production MCP + internal REST |
| `https://stockroom-auth.meenathemes.workers.dev` | Stockroom-only Better Auth audience for production |
| `https://stockroom-auth.meenathemes.workers.dev/identity` | Stockroom bearer identity verification |
| `https://stockroom-sales-staging.meenathemes.workers.dev` | Stockroom staging MCP + internal REST |
| `https://stockroom-auth-staging.meenathemes.workers.dev` | Stockroom-only Better Auth audience for staging |
| `https://stockroom-sales-staging.meenathemes.workers.dev/ui/dashboard` | hosted MCP Apps dashboard host |
| `https://stockroom-sales.meenathemes.workers.dev/ui/dashboard` | hosted production MCP Apps dashboard host |
| `https://stockroom-sales.meenathemes.workers.dev/ui/widget/dashboard` | embeddable dashboard MCP App widget |

The hosted MCP Apps UI performs browser OAuth 2.1 + PKCE, then calls MCP
`tools/call get_dashboard` and posts the structured result into the embedded
`ui://stockroom/dashboard.html` widget. Stockroom verifies bearer tokens through
the `AUTH` service binding first and falls back to `AUTH_IDENTITY_URL`; tokens are
audience-checked against `AUTH_AUDIENCE`.

The hosted dashboard also exposes `Upgrade to Pro` and `Upgrade to Team`, which
call MCP `upgrade_plan`, create a Stripe subscription checkout, and redirect to
Stripe. Stripe returns to `/success` or `/cancel`, and
`/api/stripe/webhook` verifies the signing secret before marking checkout paid
and changing the company plan.

Stockroom Stripe variables are `STRIPE_SECRET_KEY` or `STRIPE_SECRET`,
`STRIPE_PUBLISHABLE_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_PRO`,
`STRIPE_PRICE_TEAM`, and `CHECKOUT_BASE_URL`. Current production/staging deploy
uses Stripe test-mode products/prices and separate webhook endpoints.

Stockroom’s `/mcp` accepts only tokens issued for
`https://stockroom-sales.meenathemes.workers.dev/mcp`; Claw tokens issued for the
separate `claw-auth` resource are rejected by the remote-identity audience check.
The internal `/api/*` surface is protected by `CLAW_STOCKROOM_INTERNAL_KEY`, and
Claw’s `stockroom_*` tools call that surface with the caller’s tenant/user/role.

MCP Apps widgets are served from `ui://stockroom/*.html`. The intent-driven
dashboard tool is `get_dashboard`, and its widget is
`ui://stockroom/dashboard.html`.

Local Stockroom commands:

```bash
cd services/stockroom
npm run typecheck
npm test
npm run db:migrate:local
npm run dev
npm run db:migrate:remote
npm run deploy
```

Remote redeploy scripts from repo root:

```bash
npm run deploy:stockroom                 # production Worker
npm run deploy:stockroom-staging         # staging Worker
npm run deploy:stockroom-auth            # production auth resource
npm run deploy:stockroom-auth-staging    # staging auth resource
```

Remote rollback:

```bash
npm run rollback:stockroom               # production Worker
npm --prefix services/stockroom exec -- wrangler rollback <version-id> --name stockroom-sales --yes

npm run rollback:stockroom-staging       # staging Worker
npm --prefix services/stockroom exec -- wrangler rollback <version-id> --name stockroom-sales-staging --yes
```

CI runs Stockroom typecheck/tests and Claw lint/tests in `.github/workflows/tests.yml`.
`deploy-stockroom.yml` and `rollback-stockroom.yml` are manual GitHub workflows that
require `secrets.CLOUDFLARE_API_TOKEN` and `secrets.CLOUDFLARE_ACCOUNT_ID`.

`services/stockroom/.env` holds production and staging Stockroom URLs/keys for local
smoke testing; root `.env` carries the production values so `docker compose` injects
them into Claw.

### Ports

| Variable | Default | |
|---|---|---|
| `CLAW_PORT` | `8787` | web UI + API |
| `CLAW_LLM_PORT` | `8085` | llama.cpp chat |
| `CLAW_EMBED_PORT` | `8086` | llama.cpp embeddings |
| `CLAW_DB_PORT` | `5436` | Postgres |

Change a port → `docker compose up -d` again (compose rewrites the port mapping).

## Performance (this machine)

Intel **i7-10510U (4C/8T), 15 GB RAM, no GPU**, `Jan-v3.5-4B-Q4_K_XL`:

| Model | prompt eval | generation |
|---|---|---|
| `Jan-v3.5-4B-Q4_K_XL` (default) | ~18–22 tok/s | ~6.5–7.1 tok/s |
| `qwen2_5-coder-7b-instruct-q4_k_m` | ~12 tok/s | ~3.4 tok/s |

Why the first turn feels slow:

1. System prompt ≈ 970 tokens + 20 tool schemas ≈ 2 400 tokens ⇒ **~3 300 tokens on step 1**
   → 2–4 min cold on this CPU, longer when the host is busy.
2. llama.cpp's **prefix cache** then serves every later step with a ~50-token delta, so
   follow-up steps run in seconds.
3. Anything that rewrites the start of the prompt — new files, new memories, new skills, the
   date rolling over — invalidates the cache and costs a full reprocess again.

Levers, in order of effect:

* `CLAW_LLM_THREADS=<physical cores>` and re-measure (hyperthreading hurt here: 6 → 7.1 tok/s,
  8 → 4.2).
* Smaller/faster model (`CLAW_MODEL`) if tool-call quality allows.
* Fewer tools or shorter schemas → fewer prompt tokens (schemas dominate).
* Fewer active skills (skills are injected every step of a turn).
* Keep `CLAW_HISTORY_MESSAGES` low.
* Nothing else should share the CPU: a second chat model or a heavy browser drops generation to
  ~2 tok/s.

## Tests & lint

```bash
docker compose exec claw python -m pytest -q                     # unit tests, no model needed
docker compose exec claw ruff check claw tests --select F,E9
docker compose exec claw python -m compileall -q claw
python3 tests/eval_retrieval.py                         # deterministic citation/abstain eval
python3 tests/e2e_chat.py "grand total revenue by region"        # real model + DB round trip
python3 tests/e2e_chat.py "run ls -la" --answer-requests allow   # approval path
```

## Routine operations

```bash
docker compose ps                      # health of all four services
docker compose logs -f claw            # agent/API logs
docker compose logs -f claw-llm        # llama.cpp timings (print_timing lines)
docker compose restart claw            # code is bind-mounted; restart to pick up changes
docker compose down                    # stop (data persists in volumes ./data + claw_pgdata)
docker compose down -v                 # stop AND wipe the database
```

Stockroom capstone check:

```bash
CLAW_STOCKROOM_INTERNAL_KEY=... ./scripts/stockroom-e2e.sh production
CLAW_STOCKROOM_STAGING_INTERNAL_KEY=... ./scripts/stockroom-e2e.sh staging
```

The script seeds an isolated D1 tenant, exercises order/import/queue/report/events,
verifies unauthenticated MCP 401, then removes the tenant.

Backup:

```bash
docker compose exec db pg_dump -U claw claw > claw_backup.sql
tar czf data.tgz data/                  # workspace (uploads/outputs)
```

## Troubleshooting

* **`input (N tokens) is larger than … (512 tokens)` from `llm-embed`** — the embedding model's
  `n_ctx_train` is 512; `--ctx-size` cannot raise it. Chunks are capped at 800 chars
  (`CLAW_CHUNK_SIZE`) for exactly this reason.
* **`LLM HTTP 400 … request (N tokens) exceeds the available context size`** — the turn is
  bigger than `CLAW_LLM_CTX` (tool schemas + a full 14-message history land near 6.3k). Raise
  it in `.env` (e.g. `CLAW_LLM_CTX=12288`) and `docker compose up -d llm`.
* **Answers ~2–3 tok/s** — check `docker compose ps`: two chat models or a busy host fight for
  the same cores. Only one `llm` service should run.
* **`exec llama-server: not found` (exit 127)** — the binary lives at `/app/llama-server` and is
  not on `PATH`; the compose command must use the absolute path.
* **Port already bound** — 5433–5435 and 11434 are often taken; this stack uses 5436/8085/8086/8787.
* **Web UI shows empty service dots** — `curl -s http://localhost:8787/api/status`; if `llm:false`
  check `docker compose logs claw-llm`.
* **Approval dialog never resolves** — 90 s timeout turns it into a denial; re-send the message.
* **Host shell hangs on an external model volume** — remove that path from `PATH` (FUSE stalls)
  before running commands.
* **Embedding/chunk mismatches after changing models** — recreate the vector store:
  `docker compose down -v && docker compose up -d --build` (or delete documents via the UI).

## Security notes

* Tool paths are resolved inside `data/`; escapes (`..`, absolute paths, symlink hops) are rejected.
* `run_shell`: destructive-command denylist, scrubbed environment, timeout, approval required.
* Memory is written **only** by the `remember` tool; the system prompt forbids storing secrets;
  every entry is deletable from the UI or `/memory`.
* Tenant data is protected by forced Postgres RLS through the non-superuser `claw_app` role;
  the tenant is set at connection startup and is never accepted as a tool argument.
* No authentication on the API — it binds `0.0.0.0`, so set `CLAW_HOST=127.0.0.1` (or firewall
  8787) before exposing it beyond localhost.
* No outbound network calls: model, embeddings, database and storage are all local.
