# Tools & skills

## Tools

29 tools are registered (`GET /api/tools`, or `/tools` in the CLI). Risk levels:

* **safe** — runs without asking (still sandboxed to `data/`).
* **privileged** — always needs approval: `run_shell`, `delete_file`, `rag_forget`.

### Files

| Tool | Risk | What it does |
|---|---|---|
| `list_files` | safe | list files/folders in `uploads/` and `outputs/` — call this first |
| `read_file` | safe | read a text file (csv, md, json, code, logs) with numbered lines |
| `write_file` | safe | write/overwrite a text file under the workspace (reports, scripts) |
| `delete_file` | **privileged** | delete a file inside the workspace |
| `convert_data` | safe | convert a tabular file to csv/json/parquet/xlsx in `outputs/` |

### Data (pandas · DuckDB · matplotlib)

| Tool | Risk | What it does |
|---|---|---|
| `profile_csv` | safe | shape, dtypes, nulls, uniqueness, numeric stats — the grounding step |
| `query_data` | safe | DuckDB SQL over a CSV/Excel/JSON/Parquet file (`FROM data`) |
| `run_python` | safe | self-contained Python snippet in the workspace (pandas, duckdb, matplotlib) with timeout |
| `make_chart` | safe | PNG chart (bar/line/scatter/hist/pie/area) → `outputs/`, returns path + plotted values. `y` accepts a column **or** a pandas expression, e.g. `units * unit_price * (1 - discount_pct/100)` with `agg="sum"` |

### PDF

| Tool | Risk | What it does |
|---|---|---|
| `read_pdf` | safe | extract text, whole or by 1-based page range (`pages='1-5'`) |
| `list_pdf_pages` | safe | page count + opening snippet of each page (cheap table of contents) |
| `pdf_tables` | safe | extract table-like structures from specific pages |

### Knowledge base (RAG)

| Tool | Risk | What it does |
|---|---|---|
| `rag_ingest` | safe | add a file/folder to the vector store (chunk → embed → store) |
| `rag_search` | safe | pgvector semantic search with typed document/chunk citations; abstains below `CLAW_RAG_MIN_SCORE` |
| `rag_documents` | safe | list ingested documents with chunk counts |
| `rag_forget` | **privileged** | remove a document **and all its chunks** |

### Sessions (paginated application data)

| Tool | Risk | What it does |
|---|---|---|
| `list_sessions` | safe | paginated session list with title filters and a `before_id` cursor |
| `session_summary` | safe | message/tool totals and top tools without loading a full transcript |
| `create_session` | safe | create an empty session |
| `delete_session` | **privileged** | delete a session and its messages/tool events |

### Database (Postgres, read-only)

| Tool | Risk | What it does |
|---|---|---|
| `db_schema` | safe | list application tables and columns before writing SQL |
| `db_query` | safe | single SELECT/WITH query in a read-only transaction with a 5 s timeout and row cap |

### Memory

| Tool | Risk | What it does |
|---|---|---|
| `remember` | safe | store a durable fact (embedded, becomes recallable) |
| `recall_memory` | safe | semantic search over stored facts (shows `#id`) |
| `forget_memory` | safe | delete a memory by id |

### Execution

| Tool | Risk | What it does |
|---|---|---|
| `run_shell` | **privileged** | shell command in the workspace: destructive-command denylist, scrubbed env, timeout, approval required |

### Mail (Go sender)

| Tool | Risk | What it does |
|---|---|---|
| `send_email` | safe | send a plain-text email via SMTP — the message is handed to the Go sender in `emailer/` (stdlib `net/smtp`, reads JSON on stdin), which is mounted at `/app/bin/claw-email-sender` |

Build the sender once (Go ≥ 1.21, or use the container image):

```bash
docker run --rm -v "$PWD:/src" -w /src/emailer golang:1.23-alpine \
  sh -c "gofmt -l -w . && CGO_ENABLED=0 go build -o /src/bin/claw-email-sender ."
```

Point the stack at your SMTP server with `CLAW_SMTP_HOST` / `CLAW_SMTP_PORT` /
`CLAW_SMTP_USER` / `CLAW_SMTP_PASS` / `CLAW_SMTP_FROM` (see
[operations.md](operations.md)). Inside compose `host.docker.internal` reaches a
mail server on the host.

### ML & agents

| Tool | Risk | What it does |
|---|---|---|
| `forecast_series` | safe | project a numeric column forward with naive / drift / linear / Holt / seasonal-naive models, each backtested on a hold-out window; returns the forecast table, the winning method with its MAE/MAPE, and saves a history+forecast PNG to `outputs/` |
| `delegate` | safe | hand a self-contained task to a specialist sub-agent (`data_analyst`, `forecasting_specialist`) and get back one written report; the sub-agent runs its own tool loop with a narrow tool set in its own session |

Sub-agents live in `claw/core/subagents.py`. Each one has its own system prompt, tool
allow-list and step budget:

| Sub-agent | Tools | Best for |
|---|---|---|
| `data_analyst` | `profile_csv`, `query_data`, `forecast_series`, `make_chart`, `run_python` | profiling a file, SQL questions, charts, a written report |
| `forecasting_specialist` | `profile_csv`, `query_data`, `forecast_series`, `make_chart` | time-series projection with honest error reporting |

A sub-agent turn is a full model call — on a CPU-only box that is minutes, so keep
delegated tasks small and let the sub-agent do the multi-step work in one go.

## Skills

Six skills ship in `claw/skills/` (`GET /api/skills`, `/skills` in the CLI):

| Skill | Role | Selected when the message contains |
|---|---|---|
| `tool-discipline` | always-on operating loop: ground → act → verify → answer | *(always: `always: true`)* |
| `csv-analysis` | profile → SQL → chart → export workflow | csv, excel, xlsx, dataframe, columns, aggregate, sum, revenue, sales, filter, group by, rows, clean |
| `pdf-workflow` | read/summarise/extract from PDFs | pdf, document, pages, extract, summarize, report, table, contract, invoice, paper |
| `rag-retrieval` | answer over an ingested corpus | search, find, documents, knowledge base, remember when, mentioned, ingest, rag, corpus, folder |
| `report-writer` | produce a markdown deliverable in `outputs/` | report, write, memo, brief, summary document, deliverable, export as markdown |
| `forecasting` | time-series projection with backtested models | forecast, predict, projection, trend, next month, next quarter, estimate, extrapolate, outlook, seasonality |

Selected skills are rendered into the `## Active skills` section of the system prompt, so they
are instructions — not examples the model has to rediscover.

### Adding a skill

Create `claw/skills/<name>.md` (hot-reloaded, no restart):

```markdown
---
name: invoicing
description: Check an invoice PDF against the purchase order.
triggers: [invoice, po number, vendor, billing]
---
# Invoice check
1. `read_pdf` the invoice, `list_pdf_pages` the PO folder first.
2. Match line items with `query_data` over the PO CSV.
3. Report mismatches as a table and `write_file` a summary into `outputs/`.
```

* `triggers` — words/phrases matched (case-insensitively) against the user message.
* `always: true` — inject into every turn regardless of triggers.
* Keep skills short; each one costs prompt tokens on **every** step of a turn.

### Adding a tool

```python
from .base import tool, ToolResult

@tool(
    name="my_tool",
    description="One sentence the model sees in the schema.",
    parameters={"type": "object",
                "properties": {"path": {"type": "string", "description": "…"}},
                "required": ["path"]},
    risk="safe",          # or "privileged" to require approval
)
def my_tool(ctx, path: str) -> ToolResult:
    target = ctx.resolve(path)          # enforced workspace sandbox
    return ToolResult(f"did something to {target.name}", ok=True)
```

Import it from the package's tool module so registration happens on load; the schema is then
automatically part of the ~2 400 tokens sent to the model (keep parameters lean).
