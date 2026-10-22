# CLI

The CLI talks to the same engine, database and model as the web UI — sessions, memory and the
knowledge base are shared.

```bash
docker compose run --rm -it claw python -m claw.cli <command>
```

Inside the app container you can drop the wrapper: `python -m claw.cli …`.

## Subcommands

| Command | Purpose |
|---|---|
| `chat` | interactive REPL (default when no command is given). `--session <id>` resumes, `--auto-approve` skips approval prompts |
| `ask <text…>` | one-shot question, prints the answer. `--session <id>` to continue a session |
| `ingest <path>` | add a file or folder to the vector knowledge base |
| `status` | health panel: llm / embed / database / documents / memories |
| `memory` | list stored memories (same as `/memory`) |
| `docs` | list ingested documents (same as `/docs`) |
| `skills` | list installed skills (same as `/skills`) |

Examples:

```bash
docker compose run --rm -it claw python -m claw.cli chat
docker compose run --rm -T  claw python -m claw.cli status
docker compose run --rm -T  claw python -m claw.cli ingest data/uploads
docker compose run --rm -T  claw python -m claw.cli ask \
  "profile data/uploads/sales_q1_q2_2026.csv and give me revenue by region"
```

## Slash commands (inside `chat`)

| Command | Action |
|---|---|
| `/help` | command panel |
| `/new` | start a new session |
| `/sessions` | list sessions (id, title, message count, updated) with the current one marked |
| `/use <id>` | switch to an existing session |
| `/docs` | knowledge-base documents + chunk counts |
| `/memory` | last 50 memories (id, kind, content, hits) |
| `/skills` | installed skills with triggers |
| `/tools` | tool registry with risk levels |
| `/status` | service status panel |
| `/remember <fact>` | store a fact directly (no model call) |
| `/ingest <path>` | add files to RAG |
| `/approve` | toggle auto-approve for privileged tools |
| `/quit`, `/exit`, `/q` | leave |

## Interactive behaviour

* Answers stream with tool cards in between (`rich` panels), the same events the web UI shows.
* Without `--auto-approve`, a privileged tool asks for confirmation inline; the model receives
  *"The user denied this action"* if you decline.
* Type `/help` if you forget a command — nothing else is required.
