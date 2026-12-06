"""
"generate_exe" button: build the Windows installer in the VirtualBox VM and publish a GitHub release.

Same file-flag pattern as the restart button (see server_restart_service): the app can't (and
shouldn't) drive VirtualBox or hold GitHub credentials, so

- the app writes ``.release-request`` in the shared data directory when the admin clicks;
- ``scripts/webable-release-watcher.sh`` (a systemd *user* service on the host, see
  ``make install-release-helper``) picks it up and runs ``scripts/windows/vm-build.sh --publish``;
- that script reports progress in ``.release-status.json``; the watcher touches
  ``.release-watcher-heartbeat`` so the UI knows whether the helper is installed.

The request file is only a flag: nothing in it is executed.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path

from app.db import DATA_ROOT

REQUEST_FILE = ".release-request"
RUNNING_FILE = ".release-running"
STATUS_FILE = ".release-status.json"
LOG_FILE = ".release-last.log"
HEARTBEAT_FILE = ".release-watcher-heartbeat"
HEARTBEAT_MAX_AGE_S = 45
REQUEST_STALE_S = 15 * 60


def _root(root: Path | None) -> Path:
    return (root or DATA_ROOT).resolve()


def _age_s(path: Path) -> float | None:
    try:
        return max(0.0, time.time() - path.stat().st_mtime)
    except OSError:
        return None


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_status(r: Path, state: str, message: str) -> None:
    tmp = r / (STATUS_FILE + ".tmp")
    tmp.write_text(
        json.dumps({"state": state, "message": message, "updated_at": datetime.utcnow().isoformat(timespec="seconds") + "Z"}),
        encoding="utf-8",
    )
    os.replace(tmp, r / STATUS_FILE)


def helper_online(root: Path | None = None) -> bool:
    age = _age_s(_root(root) / HEARTBEAT_FILE)
    return age is not None and age <= HEARTBEAT_MAX_AGE_S


def busy(root: Path | None = None) -> bool:
    r = _root(root)
    req = _age_s(r / REQUEST_FILE)
    return (req is not None and req <= REQUEST_STALE_S) or (r / RUNNING_FILE).exists()


def request_build(username: str, root: Path | None = None) -> dict:
    """Queue a build+publish. ``queued`` is False if one is already queued or running."""
    r = _root(root)
    queued = False
    if not busy(r):
        payload = {"requested_at": datetime.utcnow().isoformat(timespec="seconds") + "Z", "by": username[:120]}
        tmp = r / (REQUEST_FILE + ".tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(tmp, r / REQUEST_FILE)
        _write_status(r, "queued", f"Requested by {payload['by']}; waiting for the release helper")
        queued = True
    return {**status(r), "queued": queued}


def _log_tail(r: Path, lines: int = 12) -> str:
    try:
        with open(r / LOG_FILE, encoding="utf-8", errors="replace") as fh:
            return "".join(fh.readlines()[-lines:])[-2000:]
    except OSError:
        return ""


def status(root: Path | None = None) -> dict:
    r = _root(root)
    st = _read_json(r / STATUS_FILE)
    url = str(st.get("url") or "")
    return {
        "helper_online": helper_online(r),
        "busy": busy(r),
        "state": st.get("state") or "idle",
        "message": str(st.get("message") or "")[:500],
        "url": url if url.startswith("https://github.com/") else "",
        "updated_at": st.get("updated_at"),
        "log_tail": _log_tail(r),
    }
