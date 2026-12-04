#!/bin/bash
# Build OpenJarvis.app, sign it with the stable local certificate
# (scripts/jarvis-sign-app.sh) and install it in /Applications.
#
# The signature stays the same across builds, so macOS keeps the
# microphone and automation permissions: no "allow" dialogs after updates.
#
#   bash scripts/jarvis-install-app.sh
set -euo pipefail

cd "$(dirname "$0")/.."
export PATH="$HOME/.cargo/bin:$HOME/.local/opt/node/bin:$PATH"
# Tauri needs a recent Rust; the default toolchain on this Mac may be older.
export RUSTUP_TOOLCHAIN="${RUSTUP_TOOLCHAIN:-stable}"

APP="frontend/src-tauri/target/release/bundle/macos/OpenJarvis.app"
(cd frontend && npx tauri build --bundles app)
git checkout -q -- frontend/tsconfig.tsbuildinfo 2>/dev/null || true
bash scripts/jarvis-sign-app.sh "$APP"

osascript -e 'quit app "OpenJarvis"' 2>/dev/null || true
sleep 2
pkill -f "jarvis voice run" 2>/dev/null || true
ditto "$APP" /Applications/OpenJarvis.app
touch /Applications/OpenJarvis.app
open -a /Applications/OpenJarvis.app
echo "OpenJarvis instalado e assinado com assinatura fixa."
