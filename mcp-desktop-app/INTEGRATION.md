# CLAW Project Integration Map

## Overview

This document shows how all pieces fit together in the CLAW ecosystem.

```
┌────────────────────────────────────────────────────────────────────┐
│                        CLAW ECOSYSTEM                              │
└────────────────────────────────────────────────────────────────────┘

┌─ CLAW (Python) ──────────────────────────────────────────────────┐
│  Local-first AI agent on consumer hardware                       │
│  • llama.cpp (local LLM: Jan-v3.5-4B)                           │
│  • 29 Tools (CSV, PDF, Python, Shell, RAG, Memory, etc.)        │
│  • Skills (markdown workflows)                                   │
│  • Memory (Postgres + pgvector)                                  │
│  • Web UI (:8787)                                                │
│  • MCP Server (:8787/mcp) ◄─────────────────────┐              │
└──────────────────────────────────────────────────│───────────────┘
                                                   │
┌─ MCP Implementations ────────────────────────────│───────────────┐
│                                                  │               │
│  mcp-server-rust/                               │               │
│  • Rust implementation of MCP protocol          │               │
│  • Semantic search with pgvector                │               │
│  • Multi-tenancy support                        │               │
│  • Production-ready                             │               │
│                                                  │               │
│  services/stockroom/                            │               │
│  • TypeScript/Cloudflare Workers                │               │
│  • Multi-tenant SaaS MCP service                │               │
│  • OAuth auth, D1 database, Durable Objects     │               │
│  • Production: stockroom-sales.meenathemes.workers.dev/mcp     │
│                                                  │               │
└──────────────────────────────────────────────────│───────────────┘
                                                   │
┌─ MCP Desktop App (THIS PROJECT) ─────────────────┼──────────────┐
│  Tauri + Rust universal MCP client              │              │
│  • Connects to ANY MCP server ◄──────────────────┘              │
│  • Browse tools, resources, prompts                            │
│  • Invoke tools with JSON args                                 │
│  • RPC logging and debugging                                   │
│  • 5-10 MB bundle, native performance                          │
│  • Cross-platform (Windows, macOS, Linux)                      │
│                                                                 │
│  UI Tabs:                                                       │
│  ├─ Servers:   Add/connect/disconnect                         │
│  ├─ Tools:     Browse and invoke                              │
│  ├─ Resources: Browse note://, skill://, ui://                │
│  ├─ Prompts:   Browse and use prompt templates                │
│  └─ RPC Log:   Request/response debugging                     │
└─────────────────────────────────────────────────────────────────┘

┌─ learn-mcp/ ─────────────────────────────────────────────────────┐
│  Tutorial: Building MCP servers on Cloudflare Workers            │
│  ✅ Step 00-02: Readiness, Hello World, Tool Design              │
│  ⚠️  Step 03-07: Resources, Auth, Databases (README only)        │
│  ✅ Step 08: Semantic Search (NOTES, delegates to CLAW)          │
│  ⚠️  Step 09-20: MCP Apps, Skills, DO, Queues, etc. (README)     │
│  ✅ Step 21: Capstone (NOTES, uses Stockroom service)            │
└──────────────────────────────────────────────────────────────────┘
```

## Component Relationships

### CLAW → MCP Server
CLAW exposes its 29 tools via MCP protocol at `http://localhost:8787/mcp`:
- File tools: `read_file`, `write_file`, `list_directory`
- Data tools: `profile_csv`, `query_data`, `make_chart`, `forecast_series`
- PDF tools: `read_pdf`, `pdf_tables`
- RAG tools: `rag_ingest`, `rag_search`, `rag_documents`
- Memory tools: `remember`, `recall_memory`
- Exec tools: `run_python`, `run_shell`
- Email: `send_email`
- Delegation: `delegate`

### mcp-server-rust → Standalone Server
Rust reimplementation of MCP protocol:
- Can run independently or alongside CLAW
- Shares pgvector/Neon integration patterns
- Production-grade type safety and performance

### services/stockroom → SaaS Product
Multi-tenant MCP service deployed on Cloudflare:
- OAuth authentication (Better Auth)
- Company/user/role management
- D1 for data, Durable Objects for state
- Queues, Workflows for async tasks
- Metered billing (Stripe)
- **15 MCP tools** for sales operations

### Desktop App → Universal Client
Connects to ALL of the above:
1. Add CLAW: `http://localhost:8787/mcp` (no token)
2. Add Stockroom: `https://stockroom-sales.meenathemes.workers.dev/mcp` (OAuth token)
3. Add any other MCP server: `http://your-server.com/mcp`

## Data Flow Example

### Scenario: User wants to query sales data via Desktop App

```
1. User opens MCP Desktop App
   ↓
2. Connects to CLAW (http://localhost:8787/mcp)
   ↓
3. Desktop App → list_tools → CLAW
   ← Returns 29 tools including "query_data"
   ↓
4. User selects "query_data" tool
   Desktop App shows input form (auto-generated from JSON Schema)
   ↓
5. User enters: {"query": "SELECT region, SUM(revenue) FROM sales GROUP BY region"}
   ↓
6. Desktop App → call_tool → CLAW
   Request: {
     "jsonrpc": "2.0",
     "method": "tools/call",
     "params": {
       "name": "query_data",
       "arguments": {"query": "..."},
       "_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}
     }
   }
   ↓
7. CLAW executes query via DuckDB
   ↓
8. CLAW ← Returns results as JSON
   ↓
9. Desktop App ← Receives and displays results
   Also logs the RPC exchange in "RPC Log" tab
```

## Deployment Scenarios

### Local Development
```bash
# Terminal 1: Start CLAW
cd /mnt/workingdir/piaic_projects/claw
docker compose up -d

# Terminal 2: Start Desktop App
cd /mnt/workingdir/piaic_projects/claw/mcp-desktop-app
npm run dev

# Connect Desktop App to CLAW at http://localhost:8787/mcp
```

### Production Use

**Desktop App as Standalone Tool:**
- Build: `npm run tauri build`
- Distribute: `.AppImage` / `.dmg` / `.exe`
- Users connect to their own MCP servers

**Corporate Deployment:**
1. Deploy Stockroom to Cloudflare Workers
2. Set up OAuth/SSO for company users
3. Distribute Desktop App to employees
4. Pre-configure server URL in app

## Code Reuse Opportunities

### Shared Types (Rust)
Both `mcp-server-rust` and `mcp-desktop-app/src-tauri` use:
```rust
pub struct McpTool { name, description, inputSchema, annotations }
pub struct McpResource { uri, name, description, mimeType }
pub struct JsonRpcRequest/Response
```

**Refactor opportunity:** Create `crates/mcp-types` shared by both.

### Shared Protocol Logic
- JSON-RPC request/response handling
- HTTP client setup (reqwest)
- MCP `_meta` envelope construction
- Error handling patterns

## Performance Characteristics

| Component | Language | Memory | Startup | Bundle Size |
|-----------|----------|--------|---------|-------------|
| CLAW | Python | ~500 MB | 5-10s | Docker image |
| mcp-server-rust | Rust | ~20 MB | <100ms | ~5 MB binary |
| Stockroom | TypeScript | 0* | 0ms | Workers edge |
| Desktop App | Rust+React | ~50 MB | <1s | 5-10 MB |

*Workers run on-demand, no persistent memory.

## Security Model

### CLAW (Local)
- No auth by default (localhost)
- Approval gates for privileged tools (`run_shell`, `delete_file`)
- Data never leaves the machine

### Stockroom (Production)
- OAuth 2.0 (Better Auth)
- Company/user/role RBAC
- Row-level security in D1
- Tenant isolation
- Rate limiting

### Desktop App
- Bearer token storage (if needed)
- HTTPS enforcement for remote servers
- No data stored locally (stateless client)
- Tauri security sandbox (no Node.js)

## Testing Matrix

| Component | Test Command | Coverage |
|-----------|--------------|----------|
| CLAW | `pytest tests/` | 27 unit tests |
| mcp-server-rust | `cargo test` | Integration tests |
| Stockroom | `npm test` (vitest) | 100+ test cases |
| Desktop App | `cargo test` (Rust) | Unit tests for client logic |
|  | Manual | UI testing |

## Learn-MCP Tutorial Integration

The `learn-mcp` repo teaches how to build Stockroom step-by-step:

| Step | Topic | Status | Notes |
|------|-------|--------|-------|
| 00-02 | Basics, Tools | ✅ Done | Full implementations |
| 03-07 | Resources, Auth, DB | ⚠️ README | Stockroom has these features |
| 08 | Semantic Search | ✅ NOTES | Delegates to CLAW pgvector |
| 09-20 | Advanced Features | ⚠️ README | Stockroom has all |
| 21 | Capstone | ✅ NOTES | Stockroom is the capstone |

**Backfill opportunity:** Create minimal implementations for steps 03-20 that students can complete, using Stockroom as reference.

## Documentation Map

```
claw/
├── README.md                 # Main CLAW documentation
├── docs/                     # Architecture, tools, skills, operations
├── mcp-server-rust/
│   └── README.md             # Rust MCP server
├── services/stockroom/
│   ├── README.md             # Stockroom features
│   └── docs/                 # API, deployment, testing
└── mcp-desktop-app/
    ├── README.md             # This desktop app (318 lines)
    ├── STATUS.md             # Build status
    └── INTEGRATION.md        # This file

learn-mcp/
├── README.md                 # Tutorial overview (47,920 bytes!)
├── step-*/README.md          # Each step's instructions
└── docs/                     # Why Workers, stack decisions, costs
```

## Next Steps

### For Users
1. Install Desktop App: `cd mcp-desktop-app && npm install && npm run dev`
2. Connect to CLAW: `http://localhost:8787/mcp`
3. Explore 29 tools, resources, prompts

### For Developers
1. **Backfill learn-mcp steps:** Implement 03-07, 09-20 as minimal Workers
2. **Shared types crate:** Extract common Rust types
3. **Desktop App enhancements:**
   - Resource reader with preview (HTML, Markdown)
   - Prompt template UI
   - Multi-server comparison view
4. **Testing:** Add E2E tests for Desktop App

### For Business
1. Deploy Stockroom to production Cloudflare account
2. Set up OAuth for customer companies
3. Distribute Desktop App as branded tool
4. Market as "AI-Native Services Firm" (see Stockroom NOTES.md)

## Summary

You now have:
- ✅ **CLAW**: Local AI agent with 29 tools
- ✅ **mcp-server-rust**: Rust MCP implementation
- ✅ **Stockroom**: Production multi-tenant SaaS MCP service
- ✅ **Desktop App**: Universal MCP client (Tauri + Rust)
- ✅ **learn-mcp**: Tutorial framework (steps 00-02, 08, 21 done)

**Everything is integrated and ready to use!** 🚀
