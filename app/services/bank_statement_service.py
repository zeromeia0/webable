"""Secure bank statement PDF storage and metadata."""

from __future__ import annotations

import hashlib
import logging
import re
import uuid
from datetime import date
from pathlib import Path
from sqlalchemy.orm import Session

from ..models import BankStatement, DatabaseInstance, WorkspaceMember
from . import banks

log = logging.getLogger("webable.bank_statement")

MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MiB
PDF_MAGIC = b"%PDF"


def _statements_dir(root: Path, instance_id: int) -> Path:
    d = root / "statements" / str(instance_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def sanitize_original_filename(name: str) -> str:
    base = Path(name or "statement").name
    base = re.sub(r"[^\w.\-]", "_", base, flags=re.UNICODE)
    if not base.lower().endswith(".pdf"):
        base = (base or "statement") + ".pdf"
    return base[:180]


MONTHS_PT = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho",
             "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"]


def standard_filename(statement_month: str, bank_name: str | None) -> str:
    """Name every uploaded statement gets, whatever it was called on disk:
    ``Extracto_Integrado_<Mês>_<Ano>_<banco>.pdf`` (e.g. Extracto_Integrado_Novembro_2026_CA.pdf).
    Known banks use their code (CA, NB…); "Other" banks their name; no bank -> left out."""
    y, m = statement_month.split("-")
    parts = ["Extracto_Integrado", MONTHS_PT[int(m) - 1], y]
    kb = banks.resolve(bank_name)
    if kb or bank_name:
        parts.append(kb.code if kb else bank_name)
    return sanitize_original_filename("_".join(parts) + ".pdf")


def _unique_filename(db: Session, instance_id: int, name: str) -> str:
    """``name``, or ``<name>_2.pdf``, ``_3``… if another statement in the workspace already has it."""
    taken = {
        r[0] for r in db.query(BankStatement.original_filename).filter(BankStatement.instance_id == instance_id)
    }
    stem, out, n = name[:-4], name, 1
    while out in taken:
        n += 1
        out = f"{stem}_{n}.pdf"
    return out


_FORBIDDEN_NAME_CHARS = re.compile(r'[\x00-\x1f<>:"/\\|?*]')


def sanitize_display_filename(name: str) -> str | None:
    """
    Clean a user-typed new name for a stored PDF. Only the download/display name changes,
    never the stored file. Spaces and accents are kept; path and reserved characters are not.
    Returns None when nothing usable is left.
    """
    base = _FORBIDDEN_NAME_CHARS.sub("_", (name or "").strip())
    base = re.sub(r"\s+", " ", base).strip()
    if base.lower().endswith(".pdf"):
        base = base[:-4]
    base = base.strip(" .")
    if not base:
        return None
    return base[:176] + ".pdf"


def rename_statement(db: Session, row: BankStatement, new_name: str) -> str | None:
    """Change only the filename shown and used for downloads. Returns an error message or None."""
    safe = sanitize_display_filename(new_name)
    if not safe:
        return "Please enter a file name."
    if safe == row.original_filename:
        return None
    clash = (
        db.query(BankStatement)
        .filter(
            BankStatement.instance_id == row.instance_id,
            BankStatement.original_filename == safe,
            BankStatement.id != row.id,
        )
        .first()
    )
    if clash:
        return "Another statement in this workspace already has that name."
    row.original_filename = safe
    db.commit()
    return None


def validate_pdf_bytes(content: bytes) -> tuple[bool, str]:
    if not content:
        return False, "Empty file."
    if len(content) > MAX_FILE_BYTES:
        return False, f"File too large (max {MAX_FILE_BYTES // (1024 * 1024)} MB)."
    if not content.startswith(PDF_MAGIC):
        return False, "Only PDF files are accepted (invalid file header)."
    # Basic MIME sniff: PDF should contain EOF marker near end (not strict)
    if b"%%EOF" not in content[-2048:]:
        return False, "Invalid or incomplete PDF."
    return True, ""


def sha256_hex(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def optional_text_excerpt(content: bytes, max_chars: int = 8000) -> str | None:
    """Start of the PDF's text (whitespace collapsed), for detecting the period and the bank.
    Same reader as the reports (pdftotext if installed, else pypdf), so both see the same text."""
    try:
        from .statement_reports.credito_agricola import pdf_text

        text = re.sub(r"\s+", " ", pdf_text(content)).strip()
        return text[:max_chars] if text else None
    except Exception as exc:  # noqa: BLE001
        log.debug("PDF text extract skipped: %s", exc)
        return None


_DATE = r"(\d{1,2}[-/.]\d{1,2}[-/.]\d{4}|\d{4}-\d{2}-\d{2})"
# "Período de 01-09-2026 a 30-09-2026" (Crédito Agrícola and other PT banks), "Statement period: 01/09/2026 - 30/09/2026",
# "Period from 2026-09-01 to 2026-09-30", ...
_PERIOD_PATTERNS = [
    re.compile(r"per[ií]odo\s*(?:de|:)?\s*" + _DATE + r"\s*(?:a|até|-|–)\s*" + _DATE, re.I),
    re.compile(r"(?:statement\s+)?period\s*(?:from|:)?\s*" + _DATE + r"\s*(?:to|-|–|until)\s*" + _DATE, re.I),
    re.compile(r"\bfrom\s+" + _DATE + r"\s+to\s+" + _DATE, re.I),
    # Novo Banco: "CONTA NB BOAS VINDAS-DO nº 0008 3940 9774 de 05.10.2026 a 05.11.2026"
    re.compile(r"\bde\s+" + _DATE + r"\s+a\s+" + _DATE, re.I),
]


def _parse_date(s: str) -> date | None:
    s = s.strip()
    try:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
            return date.fromisoformat(s)
        d, m, y = re.split(r"[-/.]", s)
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def detect_statement_period(text: str | None) -> dict | None:
    """
    Find the period a statement covers from its text. Banks often name the file after the issue
    month (e.g. the "October" statement covers September), so the period printed inside wins.
    Returns {"month": "YYYY-MM", "start": date, "end": date} using the month most of the period falls in.
    """
    if not text:
        return None
    flat = re.sub(r"\s+", " ", text)
    for pat in _PERIOD_PATTERNS:
        for m in pat.finditer(flat):
            start, end = _parse_date(m.group(1)), _parse_date(m.group(2))
            if not start or not end:
                continue
            if end < start:
                start, end = end, start
            if (end - start).days > 400:
                continue
            mid = start + (end - start) / 2
            return {"month": mid.strftime("%Y-%m"), "start": start, "end": end}
    return None


def find_duplicates(
    db: Session,
    instance_id: int,
    *,
    sha256: str,
    statement_month: str,
    bank_name: str | None,
) -> str | None:
    q = db.query(BankStatement).filter(BankStatement.instance_id == instance_id)
    if q.filter(BankStatement.sha256 == sha256).first():
        return "A statement with the same file content is already uploaded."
    bn = (bank_name or "").strip()
    if bn:
        dup = (
            q.filter(
                BankStatement.statement_month == statement_month,
                BankStatement.bank_name == bn,
            ).first()
        )
        if dup:
            return f"You already have a statement for {statement_month} from this bank."
    return None


def list_for_instance(db: Session, instance_id: int) -> list[BankStatement]:
    return (
        db.query(BankStatement)
        .filter(BankStatement.instance_id == instance_id)
        .order_by(BankStatement.statement_month.desc(), BankStatement.created_at.desc())
        .all()
    )


def get_owned(db: Session, user_id: int, statement_id: int) -> BankStatement | None:
    return (
        db.query(BankStatement)
        .join(DatabaseInstance)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == DatabaseInstance.id)
        .filter(
            BankStatement.id == statement_id,
            WorkspaceMember.user_id == user_id,
        )
        .first()
    )


def save_statement(
    db: Session,
    root: Path,
    inst: DatabaseInstance,
    user_id: int,
    *,
    content: bytes,
    original_filename: str,
    statement_month: str,
    bank_name: str | None,
) -> tuple[BankStatement | None, str | None]:
    """Save a statement. The period printed in the PDF overrides the typed month; the returned row carries ``detection``."""
    ok, err = validate_pdf_bytes(content)
    if not ok:
        log.warning("bank statement validation failed: %s", err)
        return None, err

    excerpt = optional_text_excerpt(content)
    detected = detect_statement_period(excerpt)
    # Known bank -> canonical name ("ca" -> "Crédito Agrícola"); otherwise kept as typed ("Other").
    bank_name = banks.normalize_bank_name(bank_name)
    if not bank_name:
        from .statement_reports import detect_bank

        found = detect_bank(excerpt)
        bank_name = found.name if found else None
    typed = (statement_month or "").strip()[:7]
    if detected:
        sm = detected["month"]
    elif re.match(r"^\d{4}-\d{2}$", typed):
        sm = typed
    elif typed:
        return None, "Statement month must be YYYY-MM."
    else:
        return None, "Couldn't find the statement period in this PDF — please pick the month it covers."
    detection = {
        "detected": bool(detected),
        "typed_month": typed or None,
        "statement_month": sm,
        "period_start": detected["start"].isoformat() if detected else None,
        "period_end": detected["end"].isoformat() if detected else None,
        "corrected": bool(detected and typed and typed != sm),
    }

    digest = sha256_hex(content)
    dup = find_duplicates(
        db,
        inst.id,
        sha256=digest,
        statement_month=sm,
        bank_name=bank_name,
    )
    if dup:
        return None, dup

    # The name on the uploader's computer is ignored: every statement gets the standard name.
    safe_name = _unique_filename(db, inst.id, standard_filename(sm, bank_name))

    stored = f"{uuid.uuid4().hex}.pdf"
    rel = f"statements/{inst.id}/{stored}"
    dest = root / rel
    dest.parent.mkdir(parents=True, exist_ok=True)

    try:
        dest.write_bytes(content)
    except OSError as exc:
        log.exception("bank statement write failed")
        return None, f"Could not save file: {exc}"

    row = BankStatement(
        instance_id=inst.id,
        owner_id=user_id,
        original_filename=safe_name,
        stored_filename=stored,
        statement_month=sm,
        bank_name=bank_name,
        file_size=len(content),
        sha256=digest,
        storage_rel_path=rel,
        text_excerpt=excerpt,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    row.detection = detection  # transient, for the upload response
    return row, None


def delete_statement(db: Session, root: Path, row: BankStatement) -> None:
    path = root / row.storage_rel_path
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        log.warning("could not delete statement file %s", path)
    db.delete(row)
    db.commit()
