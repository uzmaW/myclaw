# Getting started

## 1. Prerequisites

* Docker + docker compose.
* A GGUF chat model on disk (default `Jan-v3.5-4B-Q4_K_XL`, 3.0 GB) and the embedding model
  `sentence-transformer-mini` (384-dim) in the same model directory.
* ~4 GB RAM for a 4B model, more for 7B/8B. CPU-only is fine; a GPU is optional.

## 2. Configure

```bash
cp .env.example .env
```

Minimum edit — point at your model folder:

```bash
CLAW_MODEL_DIR=/path/to/models      # folder containing <model>/model.gguf
CLAW_MODEL=Jan-v3.5-4B-Q4_K_XL      # sub-folder of CLAW_MODEL_DIR
```

Everything else has working defaults (ports, threads, step budget). See
[operations.md](operations.md) for the full table.

## 3. Start

```bash
docker compose up -d --build
```

Four services come up (see [architecture.md](architecture.md)):

| Service | Role | Health |
|---|---|---|
| `claw` | FastAPI + agent loop + web UI, port **8787** | `curl -fsS localhost:8787/api/status` |
| `claw-llm` | llama.cpp chat server, port **8085** | `curl -fsS localhost:8085/health` |
| `claw-llm-embed` | llama.cpp embeddings, port **8086** | `curl -fsS localhost:8086/health` |
| `claw-db` | Postgres 16 + pgvector, port **5436** | `docker compose ps` → healthy |

Check everything at once:

```bash
curl -s http://localhost:8787/api/status
# {"model":"Jan-v3.5-4B-Q4_K_XL","llm":true,"embed":true,"database":true,
#  "memories":0,"documents":0,"chunks":0,...}
```

## 4. Open the web UI

<http://localhost:8787> — full walkthrough in [web-ui.md](web-ui.md).

1. Drop a CSV or PDF into **Workspace** (left panel); supported files are ingested into the
   vector store automatically.
2. Ask something: *"profile the sales CSV and give me total revenue by region"*.
3. Watch the tool cards stream in; privileged tools pop an **Approval required** dialog.

## 5. Or use the CLI (same engine, same memory)

```bash
docker compose run --rm -it claw python -m claw.cli chat      # interactive REPL
docker compose run --rm -T claw python -m claw.cli status     # health panel
docker compose run --rm -T claw python -m claw.cli ingest data/uploads
docker compose run --rm -T claw python -m claw.cli ask "profile data/uploads/sales.csv"
```

Slash commands inside `chat`: `/new /sessions /use <id> /docs /memory /skills /tools /status
/remember <fact> /ingest <path> /approve /quit` — see [cli.md](cli.md).

## 6. First prompts worth trying

* *"profile the sales CSV, grand total revenue and revenue by region"* → `profile_csv` + `query_data`
* *"which privileged tools require approval, per the handbook?"* → `rag_search` over an ingested PDF
* *"chart total revenue by region and save it"* → `make_chart`, PNG lands in `data/outputs/`
* *"remember that my company is Acme Analytics"* → `remember`, recalled in every later session

> **Expect the first turn to be slow** (~2–4 min on a 4C/8T laptop): step one processes ~3 300
> tokens (system prompt + 20 tool schemas). llama.cpp's prefix cache then serves later steps
> with a ~50-token delta, so follow-ups are seconds. Details in [operations.md](operations.md).

## 7. Verify the installation

```bash
docker compose exec claw python -m pytest -q          # unit tests, no model needed
docker compose exec claw ruff check claw tests --select F,E9
docker compose exec claw python -m compileall -q claw
python3 tests/e2e_chat.py "hello"                     # real end-to-end run over the API
```
