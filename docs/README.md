# CLAW documentation

CLAW is a local-first, persistent AI agent: a small open model served by llama.cpp, a tools
layer for real work, markdown **skills** that teach repeatable workflows, and long-term
**memory** in Postgres + pgvector. Nothing leaves your machine.

**Web interface: <http://localhost:8787>**

## Guides

| Doc | What it covers |
|---|---|
| [getting-started.md](getting-started.md) | Install, first run, first task, health checks |
| [web-ui.md](web-ui.md) | The web interface at `http://localhost:8787`: panels, streaming, approvals |
| [architecture.md](architecture.md) | Services, the agent loop, system prompt, persistence |
| [api.md](api.md) | HTTP endpoints + the NDJSON streaming event protocol |
| [tools-and-skills.md](tools-and-skills.md) | All 25 tools (risk levels), all 6 skills, sub-agents, adding your own |
| [cli.md](cli.md) | CLI subcommands and slash commands |
| [operations.md](operations.md) | Configuration, performance tuning, tests, troubleshooting, security |
| [demo-video.md](demo-video.md) | How the customer demo video is recorded and polished |

## Quick reference

```bash
docker compose up -d --build          # start everything
open http://localhost:8787            # web UI
docker compose ps                     # should show 4 containers, Up/healthy
curl -s http://localhost:8787/api/status | python3 -m json.tool
```

Ports (all overridable via `CLAW_*` in `.env`): **8787** web · **8085** chat model ·
**8086** embeddings · **5436** Postgres.
