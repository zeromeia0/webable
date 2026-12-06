"""Upgrading someone else's install: seeded default-password accounts must not take over."""

import tempfile
from pathlib import Path

from sqlalchemy import create_engine, text

from app import auth
from app.db import Base
from app.services import db_safety

PUBLIC = auth.PUBLICLY_KNOWN_PASSWORDS


def _old_install(users):
    """A fresh app DB shaped like an old install. users: [(username, password, owns_workspace)]."""
    path = Path(tempfile.mkdtemp()) / "webable_app.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with engine.begin() as c:
        for i, (name, pw, owns) in enumerate(users, start=1):
            c.execute(
                text("INSERT INTO users (id, username, password_hash, enable_iefp_mode, is_admin, must_change_password, created_at) "
                     "VALUES (:i, :n, :h, 0, 0, 0, '2026-01-01')"),
                {"i": i, "n": name, "h": auth.hash_password(pw)},
            )
            if owns:
                c.execute(
                    text("INSERT INTO database_instances (owner_id, name, mode, currency, finance_db_path, logic_db_path, is_active, kind, "
                         "include_member_expenses, health_status, last_sync_status, created_at) "
                         "VALUES (:i, 'WS', 'general', 'EUR', 'f.db', 'l.db', 1, 'personal', 0, 'healthy', 'x', '2026-01-01')"),
                    {"i": i},
                )
    return engine


def _users(engine):
    with engine.connect() as c:
        return {r[0]: (bool(r[1]), bool(r[2])) for r in c.execute(text("SELECT username, is_admin, must_change_password FROM users"))}


def test_unused_seeded_accounts_removed_and_real_user_is_owner():
    engine = _old_install([("seed-a", PUBLIC[0], False), ("seed-b", PUBLIC[1], False), ("maria", "maria-password", True)])
    db_safety.migrate_app_schema(engine)
    assert _users(engine) == {"maria": (True, False)}


def test_seeded_account_with_data_is_kept_but_locked_and_not_owner():
    engine = _old_install([("seed-a", PUBLIC[0], True), ("maria", "maria-password", False)])
    db_safety.migrate_app_schema(engine)
    assert _users(engine) == {"seed-a": (False, True), "maria": (True, False)}


def test_migration_is_idempotent():
    engine = _old_install([("seed-a", PUBLIC[0], False), ("maria", "maria-password", True), ("joao", "joao-password", True)])
    db_safety.migrate_app_schema(engine)
    db_safety.migrate_app_schema(engine)
    assert _users(engine) == {"maria": (True, False), "joao": (False, False)}
