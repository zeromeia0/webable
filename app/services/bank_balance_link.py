"""
Link a net-worth balance (the emergency fund) to a bank: the balance is then always the closing
balance of that bank's most recent uploaded statement, and updates by itself whenever a statement
is uploaded or deleted. For now only Revolut statements carry a balance we read (all accounts
and savings together), see statement_reports/revolut.py.

Also builds the month-by-month Revolut overview (how much you put in, took out, earned in
interest, and what was left) shown on the Reports page.
"""
from __future__ import annotations

import logging
import threading
from datetime import date
from pathlib import Path

from sqlalchemy.orm import Session

from ..models import BankStatement, DatabaseInstance
from . import bank_statement_service, net_worth_service, statement_reports

log = logging.getLogger("webable.balance_link")

LINKABLE_BANKS = ("REV",)
LINK_KEY = "emergency_fund"

# Parsed statement numbers, by file hash (statements never change once uploaded).
_cache: dict[str, dict | None] = {}
_cache_lock = threading.Lock()


def statement_bank(row: BankStatement) -> str | None:
    rb = statement_reports.get_bank(row.bank_name) or (
        None if row.bank_name else statement_reports.detect_bank(row.text_excerpt)
    )
    return rb.code if rb else None


def statement_numbers(root: Path, row: BankStatement) -> dict | None:
    """Month summary of a Revolut statement (see revolut.summarize), None if it can't be read."""
    with _cache_lock:
        if row.sha256 in _cache:
            return _cache[row.sha256]
    path = root / row.storage_rel_path
    out = None
    if path.is_file():
        try:
            from .statement_reports import revolut

            out = revolut.summarize(path.read_bytes())
        except Exception as exc:  # noqa: BLE001 — unreadable / not a Revolut statement
            log.warning("statement %s: %s", row.id, exc)
    with _cache_lock:
        _cache[row.sha256] = out
    return out


def bank_months(db: Session, root: Path, instance_id: int, bank: str = "REV") -> list[dict]:
    """Every readable statement of ``bank`` in the workspace, oldest month first:
    ``{"statement_id", "filename", **revolut.summarize()}``. Same month twice -> the newer upload."""
    by_month: dict[str, dict] = {}
    for row in bank_statement_service.list_for_instance(db, instance_id):
        if statement_bank(row) != bank:
            continue
        nums = statement_numbers(root, row)
        if not nums or not nums.get("month"):
            continue
        prev = by_month.get(nums["month"])
        if prev and prev["_uploaded"] >= row.created_at:
            continue
        by_month[nums["month"]] = {"statement_id": row.id, "filename": row.original_filename,
                                   "_uploaded": row.created_at, **nums}
    months = [by_month[k] for k in sorted(by_month)]
    for m in months:
        m.pop("_uploaded", None)
    return months


def overview(db: Session, root: Path, instance_id: int, bank: str = "REV") -> dict | None:
    """Revolut overview for the Reports page; None when the workspace has no Revolut statements."""
    months = bank_months(db, root, instance_id, bank)
    if not months:
        return None
    r2 = lambda v: round(v, 2)  # noqa: E731
    return {
        "bank": bank,
        "months": months,
        "totals": {
            "put_in": r2(sum(m["put_in"] for m in months)),
            "taken_out": r2(sum(m["taken_out"] for m in months)),
            "interest": r2(sum(m["interest"] for m in months)),
            "invested": r2(sum(m["by_kind"].get("invest", 0) for m in months)),
            "opening": months[0]["opening"],
            "closing": months[-1]["closing"],
            "as_of": months[-1]["period_end"],
        },
    }


def link(db: Session, root: Path, inst: DatabaseInstance, bank: str | None) -> dict | None:
    """Link the emergency fund to ``bank`` (None = unlink, the balance keeps its last value)."""
    if bank and bank not in LINKABLE_BANKS:
        raise ValueError("Only Revolut statements can be linked for now.")
    net_worth_service.set_link(inst.finance_db_path, LINK_KEY, bank)
    return sync(db, root, inst) if bank else None


def sync(db: Session, root: Path, inst: DatabaseInstance) -> dict | None:
    """If the emergency fund is linked to a bank, set it to the latest statement's closing balance
    and write each statement's closing balance into the net-worth history (on its last day).
    Returns the link (or None). Cheap when nothing changed: statements are parsed once."""
    links = net_worth_service.get_links(inst.finance_db_path)
    lk = links.get(LINK_KEY)
    if not lk:
        return None
    months = bank_months(db, root, inst.id, lk["bank"])
    if not months:
        if lk.get("statement_id"):  # its statements were deleted: keep the balance, forget the source
            net_worth_service.set_link(inst.finance_db_path, LINK_KEY, lk["bank"])
        return net_worth_service.get_links(inst.finance_db_path).get(LINK_KEY)
    latest = months[-1]
    amount = latest["closing"]
    changed = (lk.get("statement_id") != latest["statement_id"] or lk.get("amount") is None
               or abs(float(lk["amount"]) - amount) > 0.004)
    current = net_worth_service.get_balances(inst.finance_db_path)[LINK_KEY]
    if changed or abs(current - amount) > 0.004:
        net_worth_service.set_balances(inst.finance_db_path, **{LINK_KEY: amount})
        today = date.today()
        for m in months:
            day = date.fromisoformat(m["period_end"])
            if day < today:
                net_worth_service.record_history_point(inst.finance_db_path, day, **{LINK_KEY: m["closing"]})
        net_worth_service.set_link(
            inst.finance_db_path, LINK_KEY, lk["bank"], statement_id=latest["statement_id"],
            statement_month=latest["month"], as_of=latest["period_end"], amount=amount,
        )
    return net_worth_service.get_links(inst.finance_db_path).get(LINK_KEY)


def safe_sync(db: Session, root: Path, inst: DatabaseInstance) -> None:
    """sync() that never breaks the page/upload that triggered it."""
    try:
        sync(db, root, inst)
    except Exception:  # noqa: BLE001
        log.exception("balance link sync failed for workspace %s", inst.id)
