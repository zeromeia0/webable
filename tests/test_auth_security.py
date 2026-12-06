"""Login sessions, sign-up policy, admin-only server actions, CSRF and upload limits."""

import base64
import uuid

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.db import SessionLocal
from app.main import app
from app.models import User, UserSession

PASSWORD = "correct-horse-battery"


@pytest.fixture()
def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _client():
    return TestClient(app, base_url="http://testserver")


def _register(client, username=None, password=PASSWORD):
    username = username or f"u-{uuid.uuid4().hex[:10]}"
    r = client.post("/register", data={"username": username, "password": password}, follow_redirects=False)
    return username, r


def test_session_cookie_is_random_not_forgeable(db):
    c = _client()
    username, r = _register(c)
    assert r.status_code == 302 and r.headers["location"] == "/dashboard"
    token = c.cookies.get(auth.SESSION_COOKIE)
    assert token and username not in base64.b64decode(token + "===", altchars=b"-_").decode("latin-1", "ignore")
    user = db.query(User).filter(User.username == username).one()

    # The old format (base64 of "id:username") must no longer log anyone in.
    forged = base64.b64encode(f"{user.id}:{username}".encode()).decode()
    attacker = _client()
    attacker.cookies.set(auth.SESSION_COOKIE, forged)
    assert attacker.get("/dashboard", follow_redirects=False).status_code in (302, 401)

    # Only a hash is stored server-side.
    row = db.query(UserSession).filter(UserSession.user_id == user.id).first()
    assert row is not None and row.token_hash != token and len(row.token_hash) == 64


def test_logout_revokes_session(db):
    c = _client()
    username, _ = _register(c)
    token = c.cookies.get(auth.SESSION_COOKIE)
    assert c.get("/dashboard", follow_redirects=False).status_code == 200
    c.post("/logout", follow_redirects=False)
    replay = _client()
    replay.cookies.set(auth.SESSION_COOKIE, token)
    assert replay.get("/dashboard", follow_redirects=False).status_code != 200


def test_short_password_rejected():
    c = _client()
    _, r = _register(c, password="short")
    assert r.headers["location"] == "/?err=short_password"


def test_server_actions_are_admin_only(db):
    c = _client()
    username, _ = _register(c)
    user = db.query(User).filter(User.username == username).one()
    user.is_admin = False
    db.commit()
    assert c.post("/api/server/restart").status_code == 403
    assert c.post("/api/update/start").status_code == 403
    assert c.post("/api/release/build").status_code == 403


def test_cross_origin_post_blocked():
    c = _client()
    _register(c)
    r = c.post("/logout", headers={"Origin": "http://evil.example"}, follow_redirects=False)
    assert r.status_code == 403
    r = c.post("/logout", headers={"Origin": "http://testserver"}, follow_redirects=False)
    assert r.status_code == 302


def test_security_headers_present():
    r = _client().get("/health")
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_oversized_upload_rejected(db, monkeypatch):
    from app.web import common

    monkeypatch.setattr(common, "MAX_UPLOAD_BYTES", 1024)
    c = _client()
    username, _ = _register(c)
    c.post("/instances/create", data={"name": "Main", "currency": "EUR"}, follow_redirects=False)
    user = db.query(User).filter(User.username == username).one()
    from app.services import workspace_service

    inst = workspace_service.list_user_workspaces(db, user)
    assert inst, "workspace should exist"
    r = c.post(
        f"/instances/{inst[0].id}/bank-statements/upload",
        files={"file": ("big.pdf", b"%PDF-1.4" + b"0" * 4096, "application/pdf")},
    )
    assert r.status_code == 413


def test_public_default_password_forces_change(db):
    c = _client()
    username, _ = _register(c)
    user = db.query(User).filter(User.username == username).one()
    user.password_hash = auth.hash_password(auth.PUBLICLY_KNOWN_PASSWORDS[0])
    user.must_change_password = True
    db.commit()

    r = c.post("/login", data={"username": username, "password": auth.PUBLICLY_KNOWN_PASSWORDS[0]}, follow_redirects=False)
    assert r.headers["location"] == "/account/password"
    # Everything else is locked until the password is changed.
    assert c.get("/dashboard", headers={"accept": "text/html"}, follow_redirects=False).headers["location"] == "/account/password"
    # Can't "change" to another public password.
    r = c.post("/account/password", data={"current_password": auth.PUBLICLY_KNOWN_PASSWORDS[0], "new_password": auth.PUBLICLY_KNOWN_PASSWORDS[1], "confirm_password": auth.PUBLICLY_KNOWN_PASSWORDS[1]}, follow_redirects=False)
    assert r.headers["location"].endswith("err=same")
    r = c.post("/account/password", data={"current_password": auth.PUBLICLY_KNOWN_PASSWORDS[0], "new_password": "a-brand-new-pass", "confirm_password": "a-brand-new-pass"}, follow_redirects=False)
    assert r.headers["location"] == "/dashboard"
    assert c.get("/dashboard", follow_redirects=False).status_code == 200
    db.refresh(user)
    assert not user.must_change_password and auth.verify_password("a-brand-new-pass", user.password_hash)


def test_anyone_can_register_any_time():
    _register(_client())
    _, r = _register(_client())
    assert r.headers["location"] == "/dashboard"
