# Quick Start - MCP Desktop App

## 🚀 TL;DR

```bash
cd /mnt/workingdir/piaic_projects/claw/mcp-desktop-app
npm install
npm run dev
```

Connect to: `http://localhost:8787/mcp` (CLAW)

---

## Build Standalone Executable

```bash
npm run tauri build
```

**Output:** `src-tauri/target/release/bundle/appimage/mcp-desktop-app_*.AppImage` (5-10 MB)

**Users run:** Just double-click the file. No installation needed!

---

## What This Is

A **universal MCP client** (like Postman for MCP servers):
- Browse tools, resources, prompts
- Invoke tools with JSON args
- View RPC request/response logs
- Connect to any MCP server (CLAW, Stockroom, custom servers)

**Tech:** Tauri + Rust backend + React frontend

---

## Prerequisites

**To build (one time):**
- Rust: `curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh`
- Node.js 18+ (you already have this)
- Linux: `sudo apt install libwebkit2gtk-4.1-dev build-essential libssl-dev`

**Users need:** Nothing! Just the executable.

---

## Full Docs

- `README.md` - Main documentation
- `BUILD_GUIDE.md` - How to create standalone executable
- `STATUS.md` - What was built
- `COMPLETE.md` - Final summary

---

**Made with ❤️ using Tauri**
