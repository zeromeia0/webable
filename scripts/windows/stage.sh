#!/usr/bin/env bash
# Assemble the Windows build tree: packaging/windows/* + the app, exactly as committed.
#
#   scripts/windows/stage.sh OUT_DIR            # from the current commit (HEAD) — used for releases
#   scripts/windows/stage.sh OUT_DIR --worktree # from the working tree (local experiments)
#
# Result (what packaging/windows/tools/build.ps1 expects as its root):
#   OUT_DIR/{app/, webapp.py, VERSION, update.md, windows_launcher.py, webable.spec, tools/, ...}
set -euo pipefail

OUT=${1:?usage: stage.sh OUT_DIR [--worktree]}
MODE=${2:-}
REPO="$(cd "$(dirname "$0")/../.." && pwd)"

rm -rf "$OUT"
mkdir -p "$OUT"
PATHS=(app webapp.py VERSION update.md packaging/windows)

if [[ "$MODE" == "--worktree" ]]; then
  tar -C "$REPO" --exclude='__pycache__' --exclude='*.pyc' -cf - "${PATHS[@]}" | tar -C "$OUT" -xf -
else
  git -C "$REPO" archive --format=tar HEAD "${PATHS[@]}" | tar -C "$OUT" -xf -
fi

# packaging/windows/* goes to the root of the build tree, next to app/.
cp -a "$OUT/packaging/windows/." "$OUT/"
rm -rf "$OUT/packaging"
rm -rf "$OUT/app/static/css/tailwind.src.css"
echo "Staged Windows build tree in $OUT ($(du -sh "$OUT" | cut -f1))"
