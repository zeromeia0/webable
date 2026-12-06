#!/usr/bin/env bash
# Build the Windows installer in the VirtualBox VM and (optionally) publish it as a GitHub release.
#
#   scripts/windows/vm-build.sh               # build + test in the VM, copy artifacts to dist/windows/
#   scripts/windows/vm-build.sh --publish     # ...then create the GitHub release with the installer
#   scripts/windows/vm-build.sh --worktree    # build uncommitted code (never combined with --publish)
#
# This is what the in-app "generate_exe" button runs (through scripts/webable-release-watcher.sh).
#
# Steps: check the release doesn't exist yet -> start the VM (GUI if possible) -> wait for SSH ->
# copy the staged source in -> run packaging/windows/vm/build-and-test.ps1 (build, silent install,
# launch, probe) -> copy the installer + portable zip out -> gh release create -> shut the VM down
# again if this script started it.
#
# Settings (environment variables):
#   WEBABLE_VM_NAME   VirtualBox VM name                 (default: webable-win11-build)
#   WEBABLE_VM_SSH    user@host for the VM's SSH server  (default: builder@127.0.0.1)
#   WEBABLE_VM_PORT   forwarded SSH port                 (default: 2222)
#   WEBABLE_VM_KEY    SSH private key                    (default: ~/.ssh/webable_vm_ed25519)
#   WEBABLE_VM_KNOWN  known_hosts file for the VM        (default: ~/.ssh/known_hosts_webable_vm)
#   WEBABLE_VM_GUI    1 = open the VirtualBox window, 0 = headless (default: 1)
#   WEBABLE_STATUS_FILE  JSON progress file for the app (optional)
set -uo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
VM_NAME="${WEBABLE_VM_NAME:-webable-win11-build}"
VM_SSH="${WEBABLE_VM_SSH:-builder@127.0.0.1}"
VM_PORT="${WEBABLE_VM_PORT:-2222}"
VM_KEY="${WEBABLE_VM_KEY:-$HOME/.ssh/webable_vm_ed25519}"
VM_KNOWN="${WEBABLE_VM_KNOWN:-$HOME/.ssh/known_hosts_webable_vm}"
VM_GUI="${WEBABLE_VM_GUI:-1}"
STATUS_FILE="${WEBABLE_STATUS_FILE:-}"
REMOTE_DIR='C:\Users\builder\webable-build'
OUT_DIR="$REPO/dist/windows"
BOOT_TIMEOUT_S=600

PUBLISH=0
WORKTREE=0
for a in "$@"; do
  case "$a" in
    --publish) PUBLISH=1 ;;
    --worktree) WORKTREE=1 ;;
    *) echo "unknown option: $a" >&2; exit 64 ;;
  esac
done
if (( PUBLISH && WORKTREE )); then
  echo "--publish builds the committed code only; drop --worktree." >&2
  exit 64
fi

json_escape() { local s=$1; s=${s//\\/\\\\}; s=${s//\"/\\\"}; s=${s//$'\n'/\\n}; s=${s//$'\r'/}; s=${s//$'\t'/ }; printf '%s' "$s"; }
status() { # state message [url]
  echo "[$(date +%H:%M:%S)] $1: $2"
  [[ -n "$STATUS_FILE" ]] || return 0
  printf '{"state":"%s","message":"%s","url":"%s","updated_at":"%s"}\n' \
    "$1" "$(json_escape "$2")" "$(json_escape "${3:-}")" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$STATUS_FILE.tmp"
  mv -f "$STATUS_FILE.tmp" "$STATUS_FILE"
}
fail() { status failed "$1"; cleanup_vm; exit 1; }

SSH_OPTS=(-i "$VM_KEY" -p "$VM_PORT" -o "UserKnownHostsFile=$VM_KNOWN" -o StrictHostKeyChecking=accept-new
  -o ConnectTimeout=5 -o BatchMode=yes -o ServerAliveInterval=30)
SCP_OPTS=(-i "$VM_KEY" -P "$VM_PORT" -o "UserKnownHostsFile=$VM_KNOWN" -o StrictHostKeyChecking=accept-new -o BatchMode=yes)
vm_ssh() { ssh "${SSH_OPTS[@]}" "$VM_SSH" "$@"; }

STARTED_VM=0
vm_state() { VBoxManage showvminfo "$VM_NAME" --machinereadable 2>/dev/null | sed -n 's/^VMState="\(.*\)"$/\1/p'; }
cleanup_vm() {
  (( STARTED_VM )) || return 0
  status running "Shutting the VM down"
  VBoxManage controlvm "$VM_NAME" acpipowerbutton >/dev/null 2>&1 || true
  for _ in $(seq 1 60); do
    [[ "$(vm_state)" == "poweroff" ]] && return 0
    sleep 3
  done
  VBoxManage controlvm "$VM_NAME" poweroff >/dev/null 2>&1 || true
}

# --- 1. what are we releasing? -------------------------------------------------------------------
cd "$REPO" || exit 1
VERSION="$(tr -d ' \r\n' < VERSION)"
SHORT="${VERSION%.0}"                       # 1.2.0 -> 1.2 (matches the existing release names)
TAG="Verified_Releases_${SHORT}"
TITLE="Windows.exe - Version ${SHORT}"
COMMIT="$(git rev-parse HEAD)"

for tool in VBoxManage ssh scp git; do
  command -v "$tool" >/dev/null || fail "$tool is not installed on this computer."
done
[[ -f "$VM_KEY" ]] || fail "SSH key for the VM not found at $VM_KEY."
VBoxManage showvminfo "$VM_NAME" >/dev/null 2>&1 || fail "VirtualBox VM '$VM_NAME' not found."

if (( PUBLISH )); then
  command -v gh >/dev/null || fail "GitHub CLI (gh) is not installed."
  gh auth status >/dev/null 2>&1 || fail "GitHub CLI isn't signed in. Run: gh auth login"
  # One click does it all: pick a free version, write release notes, commit + push everything.
  status running "Preparing the release (version, notes, commit, push)"
  prep_out="$(python3 scripts/windows/prepare_release.py 2>&1)"; prep_rc=$?
  echo "$prep_out"
  (( prep_rc == 0 )) || fail "Preparing the release failed: $(grep '^ERROR' <<< "$prep_out" | tail -1)"
  VERSION="$(tail -1 <<< "$prep_out")"
  SHORT="${VERSION%.0}"
  TAG="Verified_Releases_${SHORT}"
  TITLE="Windows.exe - Version ${SHORT}"
  COMMIT="$(git rev-parse HEAD)"
fi

# --- 2. stage the source -------------------------------------------------------------------------
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
status running "Staging Webable $VERSION (${COMMIT:0:7}) for the Windows build"
if (( WORKTREE )); then
  bash scripts/windows/stage.sh "$STAGE/src" --worktree >/dev/null || fail "Staging the source failed."
else
  bash scripts/windows/stage.sh "$STAGE/src" >/dev/null || fail "Staging the source failed."
fi
tar -C "$STAGE/src" -cf "$STAGE/webable-src.tar" . || fail "Packing the source failed."

# --- 3. start the VM and wait for SSH --------------------------------------------------------------
# Windows is already installed on the VM's disk; a leftover install disc whose .iso has since been
# moved or deleted stops VirtualBox from booting at all. Eject any optical image that's missing.
eject_missing_discs() {
  local info ctl key path port dev
  info="$(VBoxManage showvminfo "$VM_NAME" --machinereadable)"
  while IFS= read -r line; do
    key="${line%%=*}"; key="${key//\"/}"; path="${line#*=}"; path="${path//\"/}"
    [[ "$path" == *.iso || "$path" == *.viso ]] || continue
    if [[ "$path" == *.viso ]]; then
      # a .viso is a recipe that imports a real .iso — check that one too
      local src; src="$(tr ' ' '\n' < "$path" 2>/dev/null | grep -m1 '\.iso$' || true)"
      [[ -f "$path" && ( -z "$src" || -f "$src" ) ]] && continue
    else
      [[ -f "$path" ]] && continue
    fi
    ctl="${key%-*-*}"; port="${key#"$ctl"-}"; dev="${port#*-}"; port="${port%-*}"
    status running "Ejecting missing install disc from the VM ($path)"
    VBoxManage storageattach "$VM_NAME" --storagectl "$ctl" --port "$port" --device "$dev" --medium emptydrive >/dev/null 2>&1 || true
  done < <(grep -E '^"[A-Za-z ]+-[0-9]+-[0-9]+"=".*"$' <<< "$info")
}

if [[ "$(vm_state)" != "running" ]]; then
  eject_missing_discs
  status running "Starting the Windows VM ($VM_NAME)"
  started=0
  if [[ "$VM_GUI" == "1" ]] && { [[ -n "${DISPLAY:-}" ]] || [[ -n "${WAYLAND_DISPLAY:-}" ]]; }; then
    VBoxManage startvm "$VM_NAME" --type gui >/dev/null 2>&1 && started=1
  fi
  if (( ! started )); then
    VBoxManage startvm "$VM_NAME" --type headless >/dev/null 2>&1 || fail "VirtualBox could not start the VM."
  fi
  STARTED_VM=1
fi
status running "Waiting for Windows to boot (SSH on port $VM_PORT)"
deadline=$(( $(date +%s) + BOOT_TIMEOUT_S ))
until vm_ssh "Write-Output ready" 2>/dev/null | grep -q ready; do
  (( $(date +%s) < deadline )) || fail "The VM didn't answer on SSH within $((BOOT_TIMEOUT_S / 60)) minutes."
  sleep 10
done

# --- 4. copy in, build, test -----------------------------------------------------------------------
status running "Copying the source into the VM"
vm_ssh "Remove-Item -Recurse -Force '$REMOTE_DIR' -ErrorAction SilentlyContinue; New-Item -ItemType Directory -Force -Path '$REMOTE_DIR' | Out-Null" \
  || fail "Could not prepare the build folder in the VM."
scp "${SCP_OPTS[@]}" -q "$STAGE/webable-src.tar" "$VM_SSH:C:/Users/builder/webable-src.tar" || fail "Copying the source into the VM failed."
vm_ssh "tar -xf C:\\Users\\builder\\webable-src.tar -C '$REMOTE_DIR'" || fail "Unpacking the source in the VM failed."

status running "Building and testing the installer in Windows (this takes a while)"
LOG="$STAGE/vm-build.log"
vm_ssh "powershell -NoProfile -ExecutionPolicy Bypass -File '$REMOTE_DIR\\vm\\build-and-test.ps1' -BuildDir '$REMOTE_DIR'" 2>&1 | tee "$LOG"
rc=${PIPESTATUS[0]}
if (( rc != 0 )) || ! grep -q 'RESULT: OK' "$LOG"; then
  fail "The Windows build or its smoke test failed: $(grep -E 'RESULT|FAILED|Error|Traceback' "$LOG" | tail -3 | tr '\n' ' ')"
fi

# --- 5. copy the artifacts out -----------------------------------------------------------------------
status running "Copying the installer out of the VM"
mkdir -p "$OUT_DIR"
SETUP="Webable-Setup-$VERSION.exe"
ZIP="Webable-$VERSION-portable-win64.zip"
scp "${SCP_OPTS[@]}" -q "$VM_SSH:C:/Users/builder/webable-build/dist/installer/$SETUP" "$OUT_DIR/" || fail "Copying $SETUP out of the VM failed."
scp "${SCP_OPTS[@]}" -q "$VM_SSH:C:/Users/builder/webable-build/dist/$ZIP" "$OUT_DIR/" 2>/dev/null || ZIP=""
cleanup_vm
STARTED_VM=0

if (( ! PUBLISH )); then
  status done "Built $OUT_DIR/$SETUP (not published)."
  exit 0
fi

# --- 6. publish ----------------------------------------------------------------------------------------
status running "Publishing $TAG to GitHub"
NOTES="$STAGE/notes.md"
{
  echo "Your computer will **(most probably)** give you a screen saying the program might not be secure, **_I'm still working on it_**. To install it, click **More info** and then **Run anyway**."
  echo
  echo "Tested on: \`Firefox, Google Chrome and OperaGX\`"
  echo
  # The "Current release" section of update.md.
  awk '/^## Current release/{p=1; next} /^## /{if(p) exit} p' update.md
  echo
  echo "Built from commit ${COMMIT}."
} > "$NOTES"
assets=("$OUT_DIR/$SETUP")
[[ -n "$ZIP" ]] && assets+=("$OUT_DIR/$ZIP")
url=$(gh release create "$TAG" "${assets[@]}" --target "$COMMIT" --title "$TITLE" --notes-file "$NOTES" --latest 2>&1) \
  || fail "gh release create failed: $url"
status done "Published $TITLE" "$url"
