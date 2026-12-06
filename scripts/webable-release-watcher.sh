#!/usr/bin/env bash
# Host-side helper for the in-app "generate_exe" button.
#
# Watches the shared data directory for .release-request (written by the app), then runs
# scripts/windows/vm-build.sh --publish: start the Windows VM, build + test the installer, publish a
# GitHub release. Progress goes to .release-status.json, which the app shows under the button.
# The request file is only a flag; nothing in it is executed.
#
# Runs as YOUR user (VirtualBox VMs, the gh login and the VM's SSH key are per-user):
#   make install-release-helper
set -u

REPO_DIR="${WEBABLE_REPO_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
DATA_DIR="${WEBABLE_HOST_DATA_DIR:-$REPO_DIR/data}"
POLL_SECONDS=2
HEARTBEAT_SECONDS=10

REQUEST="$DATA_DIR/.release-request"
RUNNING="$DATA_DIR/.release-running"
STATUS="$DATA_DIR/.release-status.json"
HEARTBEAT="$DATA_DIR/.release-watcher-heartbeat"
LOG="$DATA_DIR/.release-last.log"

mkdir -p "$DATA_DIR"
echo "Webable release helper watching $DATA_DIR (repo: $REPO_DIR)"

last_heartbeat=0
while true; do
  now=$(date +%s)
  if (( now - last_heartbeat >= HEARTBEAT_SECONDS )); then
    touch "$HEARTBEAT"
    last_heartbeat=$now
  fi
  if [[ -f "$REQUEST" ]]; then
    mv -f "$REQUEST" "$RUNNING"
    echo "Release build requested: $(head -c 300 "$RUNNING" 2>/dev/null)"
    : > "$LOG"
    WEBABLE_STATUS_FILE="$STATUS" bash "$REPO_DIR/scripts/windows/vm-build.sh" --publish >> "$LOG" 2>&1 &
    pid=$!
    # Keep the heartbeat fresh during the (long) build so the app still sees the helper as online.
    while kill -0 "$pid" 2>/dev/null; do
      touch "$HEARTBEAT"
      sleep "$POLL_SECONDS"
    done
    wait "$pid"
    echo "Release build finished with exit code $?"
    rm -f "$RUNNING"
    last_heartbeat=0
  fi
  sleep "$POLL_SECONDS"
done
