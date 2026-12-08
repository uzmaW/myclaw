# MCP Desktop App

> **⚡ READY TO TEST!**  
> Test server running at `http://localhost:9999/mcp` (PID: 219424)  
> Run: `npm run dev` and connect!

A universal **Tauri + Rust** desktop application for connecting to any MCP (Model Context Protocol) server over HTTP.

## Features

✅ **Multi-Server Support** - Connect to multiple MCP servers (CLAW, Stockroom, etc.)  
✅ **Tool Browser** - Browse and invoke tools with interactive forms  
✅ **Resource Browser** - View MCP resources (notes, skills, ui:// widgets)  
✅ **Prompt Browser** - Browse and use MCP prompts  
✅ **RPC Log** - Live JSON-RPC request/response logging  
✅ **Native Performance** - Rust backend with React frontend  
✅ **Small Bundle** - ~5-10 MB (vs Electron's 50+ MB)  
✅ **Cross-Platform** - Windows, macOS, Linux from one codebase

## Architecture

```
┌─────────────────────────────────────────┐
│         React + TypeScript UI           │
│  (Server Manager, Tool Browser, etc.)   │
└───────────────┬─────────────────────────┘
                │ Tauri IPC
┌───────────────▼─────────────────────────┐
│          Rust Backend (Tauri)           │
│  • MCP HTTP Client (reqwest)            │
│  • JSON-RPC 2.0 protocol                │
│  • Server state management              │
│  • RPC logging                          │
└───────────────┬─────────────────────────┘
                │ HTTP/JSON-RPC
┌───────────────▼─────────────────────────┐
│         MCP Servers                     │
│  • CLAW (http://localhost:8787/mcp)     │
│  • Stockroom (Cloudflare Workers)       │
│  • Any HTTP MCP server                  │
└─────────────────────────────────────────┘
```

## Prerequisites

- **Rust** 1.70+ (install from [rustup.rs](https://rustup.rs/))
- **Node.js** 18+ and npm
- **Tauri CLI**: `cargo install tauri-cli` (or use `npm run tauri`)

### Platform-Specific Requirements

**Linux:**
```bash
sudo apt install libwebkit2gtk-4.1-dev \
  build-essential \
  curl \
  wget \
  file \
  libssl-dev \
  libayatana-appindicator3-dev \
  librsvg2-dev
```

**macOS:**
```bash
xcode-select --install
```

**Windows:**
- Install [Microsoft Visual Studio C++ Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/)
- Install [WebView2](https://developer.microsoft.com/en-us/microsoft-edge/webview2/)

## Quick Start

### 1. Install Dependencies

```bash
# Install frontend dependencies
npm install

# Rust dependencies are managed by Cargo automatically
```

### 2. Development Mode

```bash
# Run in development mode (hot reload enabled)
npm run dev

# Or with Tauri CLI directly
cargo tauri dev
```

This starts:
- Vite dev server at `http://localhost:5173`
- Tauri window with the React app

### 3. Build for Production

```bash
# Build optimized binary
npm run tauri build

# Or
cargo tauri build
```

The compiled app will be in `src-tauri/target/release/`.

Installers are in `src-tauri/target/release/bundle/`:
- **Linux**: `AppImage` or `deb`
- **macOS**: `dmg` or `app`
- **Windows**: `exe` or `msi`

## Usage

### Connect to a Server

1. Launch the app
2. Go to **Servers** tab
3. Fill in:
   - **Name**: `CLAW` (or any name)
   - **URL**: `http://localhost:8787/mcp`
   - **Token**: (optional, if server requires auth)
4. Click **Connect**

### Pre-configured Servers

**CLAW (Local):**
- URL: `http://localhost:8787/mcp`
- No token needed
- Start CLAW: `cd ../claw && docker compose up -d`

**Stockroom (Cloudflare Workers):**
- URL: `https://stockroom-sales.meenathemes.workers.dev/mcp`
- Token: Required (OAuth)

### Browse and Invoke Tools

1. Select a connected server
2. Go to **Tools** tab
3. Click on a tool to see its schema
4. Enter arguments as JSON: `{"key": "value"}`
5. Click **Invoke Tool**

### View Resources

1. Go to **Resources** tab
2. Browse available resources:
   - `note://` - Notes
   - `skill://` - Skills
   - `ui://` - MCP Apps widgets

### RPC Log

The **RPC Log** tab shows:
- Timestamp
- Method called
- Request payload
- Response/Error
- Duration in milliseconds

## Project Structure

```
mcp-desktop-app/
├── src-tauri/              # Rust backend (Tauri)
│   ├── src/
│   │   ├── main.rs         # Tauri app entry point
│   │   ├── commands.rs     # Tauri commands (IPC handlers)
│   │   ├── mcp_client.rs   # MCP HTTP client
│   │   └── types.rs        # Shared types
│   ├── Cargo.toml
│   ├── tauri.conf.json     # Tauri configuration
│   └── build.rs
├── src/                    # React frontend
│   ├── App.tsx             # Main UI component
│   ├── App.css             # Styling
│   └── main.tsx            # React entry point
├── package.json
├── vite.config.ts
├── tsconfig.json
└── README.md
```

## Tauri Commands (Rust ↔ React Bridge)

| Command | Description |
|---------|-------------|
| `connect_server` | Connect to an MCP server |
| `disconnect_server` | Disconnect from a server |
| `list_servers` | List all connected servers |
| `list_tools` | List tools from a server |
| `call_tool` | Invoke a tool |
| `list_resources` | List resources |
| `read_resource` | Read a specific resource |
| `list_prompts` | List prompts |
| `get_prompt` | Get a prompt with arguments |
| `get_rpc_log` | Get the RPC log |
| `clear_rpc_log` | Clear the RPC log |

## Development

### Hot Reload

The dev server watches for changes:
- **Frontend (src/)**: Instant hot reload via Vite
- **Backend (src-tauri/src/)**: Requires restart (Cargo rebuild)

### Debugging

**Frontend:**
- Open DevTools in the Tauri window (Cmd/Ctrl + Shift + I)
- Or enable in `src-tauri/tauri.conf.json`: `"devtools": true`

**Backend:**
- Rust logs appear in the terminal running `npm run dev`
- Use `println!()` or `dbg!()` for debugging

## Testing

```bash
# Run frontend tests (if added)
npm test

# Check Rust code
cd src-tauri
cargo check
cargo clippy
```

## Building for Distribution

```bash
# Build release version
npm run tauri build

# The output will be in src-tauri/target/release/bundle/
```

### Code Signing (macOS/Windows)

For production distribution, you'll need to sign the app. See:
- [Tauri: Signing macOS Apps](https://tauri.app/v1/guides/distribution/sign-macos)
- [Tauri: Signing Windows Apps](https://tauri.app/v1/guides/distribution/sign-windows)

## Integration with CLAW

This app is designed to work seamlessly with CLAW:

1. **Start CLAW:**
   ```bash
   cd /mnt/workingdir/piaic_projects/claw
   docker compose up -d
   ```

2. **Launch MCP Desktop App**

3. **Connect to CLAW:**
   - Name: `CLAW`
   - URL: `http://localhost:8787/mcp`

4. **Explore CLAW's tools:**
   - `profile_csv`, `query_data`, `make_chart`
   - `read_pdf`, `pdf_tables`
   - `rag_ingest`, `rag_search`
   - `remember`, `recall_memory`
   - And 20+ more

## Comparison: Tauri vs Electron

| Feature | Tauri (This App) | Electron |
|---------|------------------|----------|
| **Bundle Size** | 5-10 MB | 50+ MB |
| **Memory Usage** | ~50 MB | 200+ MB |
| **Backend** | Rust | Node.js |
| **Webview** | Native (WebKit/Edge) | Chromium |
| **Startup Time** | Fast | Slower |
| **Security** | Excellent | Good (needs hardening) |
| **Build Time** | Medium (Rust compilation) | Fast |

## Troubleshooting

### "Command not found: tauri"
```bash
npm install @tauri-apps/cli --save-dev
```

### Linux: Missing dependencies
```bash
sudo apt install libwebkit2gtk-4.1-dev
```

### Build errors on macOS
```bash
xcode-select --install
rustup update
```

### "Failed to connect to server"
- Ensure the MCP server is running
- Check the URL (include `/mcp` path)
- Verify CORS settings on the server

## Contributing

This is part of the CLAW project. Contributions welcome!

## License

MIT

## Related Projects

- [CLAW](../README.md) - Local-first AI agent
- [mcp-server-rust](../mcp-server-rust/) - Rust MCP server
- [services/stockroom](../services/stockroom/) - Multi-tenant MCP service
- [learn-mcp](../../learn-mcp/) - MCP tutorial

---

Built with ❤️ using [Tauri](https://tauri.app/) + [React](https://react.dev/)
