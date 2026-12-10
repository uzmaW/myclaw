# Building Standalone Executable - MCP Desktop App

## Overview

Create a **single standalone executable** that users can download and run **without installing Node.js, Rust, or any dependencies**.

## Quick Answer

```bash
cd /mnt/workingdir/piaic_projects/claw/mcp-desktop-app

# 1. Install dependencies (one time)
npm install

# 2. Build standalone executable
npm run tauri build

# 3. Find the executable
# Linux:   src-tauri/target/release/bundle/appimage/mcp-desktop-app_0.1.0_amd64.AppImage
# macOS:   src-tauri/target/release/bundle/dmg/MCP Desktop_0.1.0_x64.dmg
# Windows: src-tauri/target/release/bundle/nsis/MCP Desktop_0.1.0_x64-setup.exe
```

**Result:** A single file (5-10 MB) that users can double-click to run. No installation needed!

---

## Step-by-Step Build Instructions

### Prerequisites (Build Machine Only)

**You need these ONCE to build, users don't need anything:**

1. **Rust** (1.70+)
   ```bash
   curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
   source $HOME/.cargo/env
   ```

2. **Node.js** (18+) and npm
   ```bash
   # Already have this from CLAW/learn-mcp work
   node --version  # Should show v18+
   ```

3. **Platform-specific build tools:**

   **Linux (Ubuntu/Debian):**
   ```bash
   sudo apt update
   sudo apt install -y \
     libwebkit2gtk-4.1-dev \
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
   - Install [Visual Studio C++ Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/)
   - Install [WebView2](https://developer.microsoft.com/microsoft-edge/webview2/)

### Build Process

#### 1. Navigate to project
```bash
cd /mnt/workingdir/piaic_projects/claw/mcp-desktop-app
```

#### 2. Install npm dependencies (one time)
```bash
npm install
```

This downloads:
- React, TypeScript
- Vite (bundler)
- Tauri npm wrapper
- Dev tools

**Output:** `node_modules/` folder (~100 MB, only needed for building)

#### 3. Build the production executable
```bash
npm run tauri build
```

**What happens:**
1. Vite compiles frontend (React → optimized JS/CSS)
2. Cargo compiles Rust backend (Tauri + our MCP client)
3. Tauri bundles everything into a platform-specific package
4. Output goes to `src-tauri/target/release/bundle/`

**Time:** 
- First build: 5-10 minutes (Rust downloads ~200 crates, compiles everything)
- Subsequent builds: 1-2 minutes (incremental)

#### 4. Find your executable

**Linux:**
```bash
ls -lh src-tauri/target/release/bundle/appimage/
# → mcp-desktop-app_0.1.0_amd64.AppImage (5-10 MB)
```

**macOS:**
```bash
ls -lh src-tauri/target/release/bundle/dmg/
# → MCP Desktop_0.1.0_x64.dmg (5-10 MB)
```

**Windows:**
```bash
dir src-tauri\target\release\bundle\nsis\
# → MCP Desktop_0.1.0_x64-setup.exe (5-10 MB)
```

---

## Distribution: What to Give Users

### Linux - AppImage (Recommended)

**File:** `mcp-desktop-app_0.1.0_amd64.AppImage`

**Users run:**
```bash
chmod +x mcp-desktop-app_0.1.0_amd64.AppImage
./mcp-desktop-app_0.1.0_amd64.AppImage
```

**No installation needed!** AppImage is a single file that runs on any Linux distro.

**Alternative:** Also creates `.deb` package:
```bash
sudo dpkg -i mcp-desktop-app_0.1.0_amd64.deb
```

### macOS - DMG

**File:** `MCP Desktop_0.1.0_x64.dmg`

**Users:**
1. Double-click `.dmg` file
2. Drag "MCP Desktop" to Applications folder
3. Launch from Applications

**Note:** For distribution outside your machine, you need to [code sign](https://tauri.app/v1/guides/distribution/sign-macos) the app.

### Windows - Installer

**File:** `MCP Desktop_0.1.0_x64-setup.exe`

**Users:**
1. Double-click `.exe`
2. Follow installer wizard
3. App installs to Program Files
4. Desktop shortcut created

**Alternative:** Portable version (no installer):
```bash
# In src-tauri/target/release/bundle/nsis/
MCP Desktop_0.1.0_x64-portable.exe
```

---

## Size Comparison

| Package Type | Size | Notes |
|-------------|------|-------|
| **AppImage** | 5-10 MB | Single file, includes everything |
| **DMG** | 5-10 MB | macOS bundle |
| **Windows EXE** | 8-12 MB | Includes installer |
| **Portable EXE** | 5-10 MB | No installer, single .exe |

**vs Electron:**
- Electron: 50-120 MB (includes Chromium)
- Tauri: 5-10 MB (uses system webview)

---

## Advanced: Cross-Compilation

Build for other platforms from one machine:

### From Linux, build for Windows (requires setup)
```bash
# Install cross-compilation tools
rustup target add x86_64-pc-windows-gnu
sudo apt install mingw-w64

# Build
npm run tauri build -- --target x86_64-pc-windows-gnu
```

### From macOS, build universal binary (Intel + Apple Silicon)
```bash
rustup target add x86_64-apple-darwin
rustup target add aarch64-apple-darwin

npm run tauri build -- --target universal-apple-darwin
```

---

## Testing the Build

### Before Distribution

1. **Test the executable:**
   ```bash
   # Linux
   ./src-tauri/target/release/bundle/appimage/mcp-desktop-app_*.AppImage
   
   # Or run the raw binary (no bundle)
   ./src-tauri/target/release/mcp-desktop-app
   ```

2. **Test connection to CLAW:**
   - Start CLAW: `cd /mnt/workingdir/piaic_projects/claw && docker compose up -d`
   - In app: Connect to `http://localhost:8787/mcp`
   - Verify tools list (should show 29 tools)

3. **Test on clean machine (VM):**
   - Copy AppImage/DMG/EXE to a fresh VM
   - Run without installing anything
   - Verify it works

---

## Distribution Checklist

### For Open Source / GitHub Release

```bash
# 1. Tag version
git tag v0.1.0
git push origin v0.1.0

# 2. Build for all platforms
npm run tauri build

# 3. Create GitHub Release
# Upload these files:
# - mcp-desktop-app_0.1.0_amd64.AppImage (Linux)
# - MCP Desktop_0.1.0_x64.dmg (macOS)
# - MCP Desktop_0.1.0_x64-setup.exe (Windows)
```

**Users download and run - that's it!**

### For Private Distribution

**Option 1: Direct Download**
- Upload to your website / S3 / Google Drive
- Share link
- Users download and run

**Option 2: Auto-Updates (Advanced)**
- Configure Tauri updater in `tauri.conf.json`
- Host update manifests
- App checks for updates automatically
- See: [Tauri Updater Guide](https://tauri.app/v1/guides/distribution/updater)

---

## Reducing Size Further

If you need smaller binaries:

1. **Strip debug symbols** (already done in release mode)
   ```toml
   # In src-tauri/Cargo.toml (already there)
   [profile.release]
   strip = true
   ```

2. **Optimize for size:**
   ```toml
   [profile.release]
   opt-level = "z"  # Already configured
   lto = true       # Already configured
   ```

3. **UPX compression (optional, not recommended):**
   ```bash
   upx --best --lzma src-tauri/target/release/mcp-desktop-app
   ```
   Can reduce to 2-3 MB, but slower startup.

---

## Common Build Errors

### Error: "command not found: cargo"
```bash
# Install Rust
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
source $HOME/.cargo/env
```

### Error: "failed to run custom build command for openssl-sys"
```bash
# Install OpenSSL dev packages
sudo apt install libssl-dev pkg-config
```

### Error: "Package webkit2gtk-4.1 was not found"
```bash
# Install WebKit
sudo apt install libwebkit2gtk-4.1-dev
```

### Error: Long compile time
- **First build:** Normal! Rust compiles 200+ crates from scratch
- **Subsequent builds:** Should be fast (incremental)
- **Speed up:** Use `sccache` or `mold` linker (advanced)

---

## What Users Need

### Users Need: NOTHING! ✅

**They just:**
1. Download the file (AppImage/DMG/EXE)
2. Run it
3. Connect to their MCP server

**They DON'T need:**
- ❌ Node.js
- ❌ Rust
- ❌ npm install
- ❌ Build tools
- ❌ Dependencies

**All bundled in the binary!**

The only requirement:
- **Linux:** System has WebKit2GTK (most distros include this)
- **macOS:** macOS 10.15+ (native webview)
- **Windows:** WebView2 (Windows 10/11 include this, or auto-downloads)

---

## CI/CD: Automated Builds

### GitHub Actions Example

Create `.github/workflows/build.yml`:

```yaml
name: Build Release

on:
  push:
    tags:
      - 'v*'

jobs:
  build-linux:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 18
      - name: Install Rust
        uses: dtolnay/rust-toolchain@stable
      - name: Install dependencies
        run: |
          sudo apt update
          sudo apt install -y libwebkit2gtk-4.1-dev build-essential curl wget file libssl-dev libayatana-appindicator3-dev librsvg2-dev
      - name: Build
        run: |
          npm install
          npm run tauri build
      - name: Upload AppImage
        uses: actions/upload-artifact@v4
        with:
          name: linux-appimage
          path: src-tauri/target/release/bundle/appimage/*.AppImage

  build-macos:
    runs-on: macos-latest
    # Similar steps for macOS

  build-windows:
    runs-on: windows-latest
    # Similar steps for Windows
```

**Result:** Every git tag creates executables for all platforms automatically!

---

## Summary

### To Build Standalone Executable:

```bash
cd /mnt/workingdir/piaic_projects/claw/mcp-desktop-app
npm install  # One time
npm run tauri build  # Creates standalone executable
```

### Result:
- **5-10 MB single file**
- **No dependencies for users**
- **Just download and run**
- **Works on Windows, macOS, Linux**

### Where to find it:
```
src-tauri/target/release/bundle/
├── appimage/
│   └── mcp-desktop-app_0.1.0_amd64.AppImage  ← Linux users run this
├── dmg/
│   └── MCP Desktop_0.1.0_x64.dmg             ← macOS users run this
└── nsis/
    └── MCP Desktop_0.1.0_x64-setup.exe       ← Windows users run this
```

**That's it! Share the file, users run it. Done.** 🚀
