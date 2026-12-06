"""
Safe database maintenance for Webable.

- Never deletes or overwrites existing user SQLite files.
- App schema changes use ALTER TABLE only (no DROP / recreate).
- Workspace finance DBs use additive column migrations in instance_service.
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from typing import TYPE_CHECKING

from app.db import DATA_ROOT

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine
from app.services import instance_service, net_worth_service, tax_service

log = logging.getLogger(__name__)

DESTRUCTIVE_WARNING = (
    "WARNING: This will permanently delete user data. "
    "Back up the data/ folder first (see README: Updating the App Without Losing Data)."
)


def data_root() -> Path:
    return DATA_ROOT


def list_user_sqlite_files(root: Path | None = None) -> list[Path]:
    """All workspace finance/logic DB files and the main app DB."""
    root = (root or DATA_ROOT).resolve()
    found: list[Path] = []
    app_db = root / "webable_app.db"
    if app_db.is_file():
        found.append(app_db)
    for pattern in ("**/*_financas.db", "**/*_logic.db"):
        found.extend(sorted(root.glob(pattern)))
    return found


def next_backup_destination(parent: Path, date_str: str | None = None) -> Path:
    """
    Next backup folder: webable-data-backup-YYYYMMDD-### (### zero-padded, sequential per day).
    """
    parent = parent.resolve()
    day = date_str or datetime.utcnow().strftime("%Y%m%d")
    prefix = f"webable-data-backup-{day}-"
    max_seq = 0
    for entry in parent.iterdir():
        if not entry.is_dir() or not entry.name.startswith(prefix):
            continue
        suffix = entry.name[len(prefix) :]
        if len(suffix) == 3 and suffix.isdigit():
            max_seq = max(max_seq, int(suffix))
    return parent / f"{prefix}{max_seq + 1:03d}"


def backup_data_directory(
    root: Path | None = None,
    dest: Path | None = None,
) -> Path:
    """
    Copy the entire data directory to a dated sequential backup folder.
    Idempotent: creates a new folder each call; never modifies the source.
    """
    root = (root or DATA_ROOT).resolve()
    if not root.is_dir():
        root.mkdir(parents=True, exist_ok=True)
    if dest is None:
        dest = next_backup_destination(root.parent)
    dest = dest.resolve()
    if dest == root or str(root).startswith(str(dest) + os.sep):
        raise ValueError("Backup destination must not be inside the live data directory.")
    if dest.exists():
        raise FileExistsError(f"Backup path already exists: {dest}")
    shutil.copytree(root, dest, symlinks=False)
    log.info("Backed up %s -> %s", root, dest)
    return dest


def migrate_app_schema(engine: "Engine") -> None:
    """Additive migrations for webable_app.db — ALTER TABLE only, never DROP."""
    from sqlalchemy import text

    with engine.begin() as conn:
        user_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()}
        if "enable_iefp_mode" not in user_cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN enable_iefp_mode BOOLEAN NOT NULL DEFAULT 0"))
        if "active_workspace_id" not in user_cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN active_workspace_id INTEGER"))
        if "is_admin" not in user_cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN is_admin BOOLEAN NOT NULL DEFAULT 0"))
        if "must_change_password" not in user_cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN must_change_password BOOLEAN NOT NULL DEFAULT 0"))
        _fix_seeded_accounts_and_owner(conn)

        existing = {row[1] for row in conn.execute(text("PRAGMA table_info(database_instances)")).fetchall()}
        if "health_status" not in existing:
            conn.execute(text("ALTER TABLE database_instances ADD COLUMN health_status TEXT NOT NULL DEFAULT 'healthy'"))
        if "last_sync_status" not in existing:
            conn.execute(
                text(
                    "ALTER TABLE database_instances ADD COLUMN last_sync_status TEXT NOT NULL DEFAULT 'Waiting for execution'"
                )
            )
        if "last_activity_at" not in existing:
            conn.execute(text("ALTER TABLE database_instances ADD COLUMN last_activity_at DATETIME"))
        if "currency" not in existing:
            # Every workspace created before multi-currency support stored EUR amounts.
            conn.execute(text("ALTER TABLE database_instances ADD COLUMN currency TEXT NOT NULL DEFAULT 'EUR'"))
        if "kind" not in existing:
            conn.execute(text("ALTER TABLE database_instances ADD COLUMN kind TEXT NOT NULL DEFAULT 'personal'"))
        if "source_workspace_id" not in existing:
            conn.execute(text("ALTER TABLE database_instances ADD COLUMN source_workspace_id INTEGER REFERENCES database_instances(id)"))
        if "include_member_expenses" not in existing:
            conn.execute(text("ALTER TABLE database_instances ADD COLUMN include_member_expenses BOOLEAN NOT NULL DEFAULT 0"))
        if _table_exists(conn, "workspace_members"):
            member_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(workspace_members)")).fetchall()}
            if "linked_workspace_id" not in member_cols:
                conn.execute(text("ALTER TABLE workspace_members ADD COLUMN linked_workspace_id INTEGER REFERENCES database_instances(id)"))

        if _table_exists(conn, "workspace_invites"):
            invite_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(workspace_invites)")).fetchall()}
            if "invitee_user_id" not in invite_cols:
                conn.execute(text("ALTER TABLE workspace_invites ADD COLUMN invitee_user_id INTEGER REFERENCES users(id)"))
            if "status" not in invite_cols:
                conn.execute(text("ALTER TABLE workspace_invites ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'"))
                conn.execute(text("UPDATE workspace_invites SET status = 'accepted' WHERE accepted_at IS NOT NULL"))
            if "responded_at" not in invite_cols:
                conn.execute(text("ALTER TABLE workspace_invites ADD COLUMN responded_at DATETIME"))
                conn.execute(text("UPDATE workspace_invites SET responded_at = accepted_at WHERE accepted_at IS NOT NULL"))
            # Legacy email invites: link to the account whose username matches the invited address.
            conn.execute(
                text(
                    "UPDATE workspace_invites SET invitee_user_id = "
                    "(SELECT u.id FROM users u WHERE lower(u.username) = lower(workspace_invites.email)) "
                    "WHERE invitee_user_id IS NULL"
                )
            )

        if _table_exists(conn, "document_categories"):
            cat_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(document_categories)")).fetchall()}
            if "position" not in cat_cols:
                conn.execute(text("ALTER TABLE document_categories ADD COLUMN position INTEGER NOT NULL DEFAULT 0"))
            if "collapsed" not in cat_cols:
                conn.execute(text("ALTER TABLE document_categories ADD COLUMN collapsed BOOLEAN NOT NULL DEFAULT 0"))

        job_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(job_runs)")).fetchall()}
        if "friendly_message" not in job_cols:
            conn.execute(text("ALTER TABLE job_runs ADD COLUMN friendly_message TEXT NOT NULL DEFAULT ''"))
        if "technical_logs" not in job_cols:
            conn.execute(text("ALTER TABLE job_runs ADD COLUMN technical_logs TEXT NOT NULL DEFAULT ''"))
        if "metrics_json" not in job_cols:
            conn.execute(text("ALTER TABLE job_runs ADD COLUMN metrics_json TEXT NOT NULL DEFAULT '{}'"))
        if "duration_ms" not in job_cols:
            conn.execute(text("ALTER TABLE job_runs ADD COLUMN duration_ms INTEGER"))

        _backfill_workspace_members(conn)


# Tables whose rows mean an account was really used (it owns or shares something).
_USER_DATA_REFS = (
    ("database_instances", "owner_id"),
    ("workspace_members", "user_id"),
    ("bank_statements", "owner_id"),
    ("documents", "owner_id"),
    ("wishlist_items", "owner_id"),
    ("user_notes", "owner_id"),
)
# Rows that only exist because an account logged in once; removed together with an unused account.
_USER_TRACE_REFS = (
    ("user_sessions", "user_id"),
    ("notifications", "user_id"),
    ("notifications", "actor_user_id"),
    ("mother_insight_events", "owner_id"),
    ("finance_audit_logs", "user_id"),
    ("workspace_invites", "invitee_user_id"),
    ("workspace_invites", "invited_by_user_id"),
)


def _fix_seeded_accounts_and_owner(conn) -> None:
    """
    Old versions created two accounts on EVERY install with passwords published in the repository.

    - Such an account that still has its default password and was never used for anything is deleted.
    - One that still has the default password but holds data is kept and must pick a new password.
    - The owner (``is_admin``: may restart/update the server) is the oldest *real* account, never one
      of those seeded accounts — otherwise, on other people's computers, the seeded account would
      become the owner and lock them out of updates.
    """
    from sqlalchemy import text

    from app.auth import uses_public_password

    seeded = [
        uid
        for uid, pw_hash in conn.execute(text("SELECT id, password_hash FROM users")).fetchall()
        if uses_public_password(pw_hash or "")
    ]
    for uid in seeded:
        used = any(
            _table_exists(conn, table)
            and conn.execute(text(f"SELECT 1 FROM {table} WHERE {col} = :id LIMIT 1"), {"id": uid}).fetchone()
            for table, col in _USER_DATA_REFS
        )
        if used:
            conn.execute(text("UPDATE users SET must_change_password = 1, is_admin = 0 WHERE id = :id"), {"id": uid})
            log.warning("User id %s still uses a publicly known default password; forcing a change.", uid)
            continue
        for table, col in _USER_TRACE_REFS:
            if _table_exists(conn, table):
                conn.execute(text(f"DELETE FROM {table} WHERE {col} = :id"), {"id": uid})
        conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": uid})
        log.warning("Removed unused account id %s that had a publicly known default password.", uid)

    if not conn.execute(text("SELECT 1 FROM users WHERE is_admin = 1 LIMIT 1")).fetchone():
        flagged = conn.execute(text("SELECT id FROM users WHERE must_change_password = 0 ORDER BY id LIMIT 1")).fetchone()
        owner = flagged or conn.execute(text("SELECT id FROM users ORDER BY id LIMIT 1")).fetchone()
        if owner:
            conn.execute(text("UPDATE users SET is_admin = 1 WHERE id = :id"), {"id": owner[0]})
            log.info("Account id %s is the owner of this install.", owner[0])


def _table_exists(conn, name: str) -> bool:
    from sqlalchemy import text

    row = conn.execute(
        text("SELECT name FROM sqlite_master WHERE type='table' AND name=:n"),
        {"n": name},
    ).fetchone()
    return row is not None


def _backfill_workspace_members(conn) -> None:
    """Ensure every existing workspace has an owner membership row."""
    from sqlalchemy import text

    if not _table_exists(conn, "database_instances"):
        return
    if not _table_exists(conn, "workspace_members"):
        return

    rows = conn.execute(text("SELECT id, owner_id FROM database_instances")).fetchall()
    for inst_id, owner_id in rows:
        exists = conn.execute(
            text(
                "SELECT 1 FROM workspace_members WHERE workspace_id = :wid AND user_id = :uid LIMIT 1"
            ),
            {"wid": inst_id, "uid": owner_id},
        ).fetchone()
        if not exists:
            conn.execute(
                text(
                    "INSERT INTO workspace_members (workspace_id, user_id, role, created_at) "
                    "VALUES (:wid, :uid, 'owner', datetime('now'))"
                ),
                {"wid": inst_id, "uid": owner_id},
            )


def migrate_workspace_sqlite(path: str | Path) -> None:
    """Apply additive migrations to a single workspace finance or logic file."""
    p = Path(path)
    if not p.is_file():
        return
    name = p.name.lower()
    conn = sqlite3.connect(str(p))
    try:
        if name.endswith("_financas.db"):
            instance_service._ensure_oneoff_schema(conn)
            instance_service._ensure_recurring_recurrence(conn)
            instance_service._ensure_savings_schema(conn)
            instance_service._ensure_entry_metadata_schema(conn)
            net_worth_service._ensure_net_worth_schema(conn)
            tax_service._ensure_tax_schema(conn)
        conn.commit()
    finally:
        conn.close()


def migrate_all_workspace_files(root: Path | None = None) -> int:
    """Migrate every workspace SQLite file under data/. Returns count migrated."""
    root = (root or DATA_ROOT).resolve()
    n = 0
    for p in list_user_sqlite_files(root):
        if p.name == "webable_app.db":
            continue
        migrate_workspace_sqlite(p)
        n += 1
    return n


def run_safe_startup_migrations(engine: "Engine") -> None:
    """Called on app startup: additive app schema + all workspace files."""
    migrate_app_schema(engine)
    count = migrate_all_workspace_files()
    log.info("Workspace SQLite additive migrations applied to %s file(s).", count)


def verify_data_dir_preserved(root: Path | None = None) -> dict:
    """Return summary of data files (for health/diagnostics)."""
    root = (root or DATA_ROOT).resolve()
    files = list_user_sqlite_files(root)
    return {
        "data_root": str(root),
        "sqlite_files": len(files),
        "paths": [str(p.relative_to(root)) if p.is_relative_to(root) else str(p) for p in files[:50]],
    }
