#!/usr/bin/env bash
# Build app/static/css/tailwind.css from the templates, so pages don't load Tailwind from a CDN.
#
# Uses Tailwind's official standalone CLI (no Node needed), pinned to one version and checked
# against the release's published SHA-256 before it runs. Cached in .cache/tailwind/.
#
#   make css            # or: bash scripts/build-css.sh
#   make css-check      # CI: fail if the committed CSS is out of date
set -euo pipefail

VERSION="3.4.17"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CACHE="$ROOT/.cache/tailwind/$VERSION"
OUT="$ROOT/app/static/css/tailwind.css"

case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) ASSET=tailwindcss-linux-x64 ;;
  Linux-aarch64 | Linux-arm64) ASSET=tailwindcss-linux-arm64 ;;
  Darwin-x86_64) ASSET=tailwindcss-macos-x64 ;;
  Darwin-arm64) ASSET=tailwindcss-macos-arm64 ;;
  MINGW* | MSYS* | CYGWIN*) ASSET=tailwindcss-windows-x64.exe ;;
  *) echo "Unsupported platform: $(uname -s)-$(uname -m)" >&2; exit 1 ;;
esac

BIN="$CACHE/$ASSET"
if [[ ! -x "$BIN" ]]; then
  mkdir -p "$CACHE"
  base="https://github.com/tailwindlabs/tailwindcss/releases/download/v$VERSION"
  echo "Downloading Tailwind CSS $VERSION ($ASSET)..."
  curl -fsSL -o "$CACHE/sha256sums.txt" "$base/sha256sums.txt"
  curl -fsSL -o "$BIN.tmp" "$base/$ASSET"
  expected=$(awk -v f="$ASSET" '$2 == f || $2 == "./"f {print $1}' "$CACHE/sha256sums.txt")
  actual=$(sha256sum "$BIN.tmp" 2>/dev/null | awk '{print $1}' || shasum -a 256 "$BIN.tmp" | awk '{print $1}')
  if [[ -z "$expected" || "$expected" != "$actual" ]]; then
    rm -f "$BIN.tmp"
    echo "Checksum mismatch for $ASSET (expected ${expected:-none}, got $actual). Aborting." >&2
    exit 1
  fi
  mv "$BIN.tmp" "$BIN"
  chmod +x "$BIN"
fi

cd "$ROOT"
"$BIN" -c tailwind.config.js -i app/static/css/tailwind.src.css -o "$OUT" --minify
echo "Built $OUT ($(wc -c < "$OUT") bytes)"
