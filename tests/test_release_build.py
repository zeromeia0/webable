"""generate_exe: the app only drops a flag file; the host helper does the work."""

import json
import os
import time

from app.services import release_build_service as rbs


def test_request_writes_flag_and_status(tmp_path):
    st = rbs.request_build("admin", root=tmp_path)
    assert st["queued"] is True and st["state"] == "queued"
    payload = json.loads((tmp_path / rbs.REQUEST_FILE).read_text())
    assert payload["by"] == "admin"


def test_second_request_is_not_queued_while_busy(tmp_path):
    rbs.request_build("admin", root=tmp_path)
    assert rbs.request_build("admin", root=tmp_path)["queued"] is False
    (tmp_path / rbs.REQUEST_FILE).unlink()
    (tmp_path / rbs.RUNNING_FILE).write_text("{}")
    assert rbs.busy(tmp_path) and rbs.request_build("admin", root=tmp_path)["queued"] is False


def test_helper_online_from_heartbeat(tmp_path):
    assert not rbs.helper_online(tmp_path)
    hb = tmp_path / rbs.HEARTBEAT_FILE
    hb.write_text("")
    assert rbs.helper_online(tmp_path)
    old = time.time() - 600
    os.utime(hb, (old, old))
    assert not rbs.helper_online(tmp_path)


def test_status_only_exposes_github_urls(tmp_path):
    (tmp_path / rbs.STATUS_FILE).write_text(json.dumps({"state": "done", "message": "ok", "url": "javascript:alert(1)"}))
    assert rbs.status(tmp_path)["url"] == ""
    (tmp_path / rbs.STATUS_FILE).write_text(
        json.dumps({"state": "done", "message": "ok", "url": "https://github.com/x/y/releases/tag/v1"})
    )
    assert rbs.status(tmp_path)["url"].startswith("https://github.com/")
