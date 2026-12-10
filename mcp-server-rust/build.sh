#!/bin/bash
# Build script for CLAW MCP Server
set -e

echo "🦀 Building CLAW MCP Server (Rust)"
echo "===================================="

# Colors
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

info() { echo -e "${GREEN}[INFO]${NC} $1"; }
warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }

# Check Rust installation
if ! command -v cargo &> /dev/null; then
    echo "Error: Rust is not installed"
    echo "Install from: https://rustup.rs"
    exit 1
fi

info "Rust version: $(rustc --version)"

# Clean previous builds
info "Cleaning previous builds..."
cargo clean

# Build release binary
info "Building release binary (this may take a few minutes)..."
cargo build --release

# Strip binary
info "Stripping debug symbols..."
strip target/release/claw-mcp-server

# Get file size
SIZE=$(du -h target/release/claw-mcp-server | cut -f1)
info "Binary size: $SIZE"

# Run tests
info "Running tests..."
cargo test --release

# Optional: Compress with UPX
if command -v upx &> /dev/null; then
    info "Compressing with UPX..."
    upx --best --lzma target/release/claw-mcp-server
    SIZE=$(du -h target/release/claw-mcp-server | cut -f1)
    info "Compressed size: $SIZE"
else
    warn "UPX not found, skipping compression"
fi

echo ""
echo "===================================="
echo "✅ Build complete!"
echo "===================================="
echo ""
echo "Binary location: target/release/claw-mcp-server"
echo "Binary size: $SIZE"
echo ""
echo "To run:"
echo "  ./target/release/claw-mcp-server"
echo ""
echo "To install systemwide:"
echo "  sudo cp target/release/claw-mcp-server /usr/local/bin/"
echo ""
