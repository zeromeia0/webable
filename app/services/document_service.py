"""User-defined PDF categories (Reports → Other documents), stored like bank statements."""

from __future__ import annotations

import logging
import re
import uuid
import zipfile
from io import BytesIO
from pathlib import Path

from sqlalchemy.orm import Session

from ..models import DatabaseInstance, Document, DocumentCategory
from .bank_statement_service import (
    sanitize_display_filename,
    sanitize_original_filename,
    sha256_hex,
    validate_pdf_bytes,
)

log = logging.getLogger("webable.documents")

MAX_CATEGORIES = 30


def _clean_category_name(name: str) -> str | None:
    n = re.sub(r"\s+", " ", (name or "").strip())[:80]
    return n or None


def list_categories(db: Session, instance_id: int) -> list[DocumentCategory]:
    return (
        db.query(DocumentCategory)
        .filter(DocumentCategory.instance_id == instance_id)
        .order_by(DocumentCategory.position.asc(), DocumentCategory.created_at.asc(), DocumentCategory.id.asc())
        .all()
    )


def reorder_categories(db: Session, instance_id: int, ids: list[int]) -> str | None:
    """Save the order of the category cards. ``ids``: every category of the workspace, top first
    (ids not listed keep their relative order after the listed ones)."""
    cats = list_categories(db, instance_id)
    by_id = {c.id: c for c in cats}
    if any(i not in by_id for i in ids):
        return "Unknown category."
    order = [by_id[i] for i in dict.fromkeys(ids)] + [c for c in cats if c.id not in set(ids)]
    for pos, c in enumerate(order):
        c.position = pos
    db.commit()
    return None


def set_collapsed(db: Session, cat: DocumentCategory, collapsed: bool) -> None:
    cat.collapsed = bool(collapsed)
    db.commit()


def list_documents(db: Session, category_id: int) -> list[Document]:
    return (
        db.query(Document)
        .filter(Document.category_id == category_id)
        .order_by(Document.doc_month.is_(None), Document.doc_month.desc(), Document.created_at.desc())
        .all()
    )


def get_category(db: Session, instance_id: int, category_id: int) -> DocumentCategory | None:
    return (
        db.query(DocumentCategory)
        .filter(DocumentCategory.id == category_id, DocumentCategory.instance_id == instance_id)
        .first()
    )


def get_document(db: Session, instance_id: int, document_id: int) -> Document | None:
    return db.query(Document).filter(Document.id == document_id, Document.instance_id == instance_id).first()


def _name_taken(db: Session, instance_id: int, name: str, exclude_id: int | None = None) -> bool:
    q = db.query(DocumentCategory).filter(DocumentCategory.instance_id == instance_id)
    if exclude_id is not None:
        q = q.filter(DocumentCategory.id != exclude_id)
    return any(c.name.casefold() == name.casefold() for c in q.all())


def create_category(db: Session, instance_id: int, name: str) -> tuple[DocumentCategory | None, str | None]:
    clean = _clean_category_name(name)
    if not clean:
        return None, "Please enter a category name."
    if clean.casefold() == "bank statements":
        return None, "Bank statements already has its own section."
    if _name_taken(db, instance_id, clean):
        return None, "You already have a category with that name."
    if db.query(DocumentCategory).filter(DocumentCategory.instance_id == instance_id).count() >= MAX_CATEGORIES:
        return None, f"You can have at most {MAX_CATEGORIES} categories."
    last = max((c.position for c in list_categories(db, instance_id)), default=-1)
    row = DocumentCategory(instance_id=instance_id, name=clean, position=last + 1)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row, None


def rename_category(db: Session, cat: DocumentCategory, name: str) -> str | None:
    clean = _clean_category_name(name)
    if not clean:
        return "Please enter a category name."
    if clean.casefold() == "bank statements":
        return "Bank statements already has its own section."
    if _name_taken(db, cat.instance_id, clean, exclude_id=cat.id):
        return "You already have a category with that name."
    cat.name = clean
    db.commit()
    return None


def _unlink(root: Path, rel: str) -> None:
    path = root / rel
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        log.warning("could not delete document file %s", path)


def delete_category(db: Session, root: Path, cat: DocumentCategory) -> None:
    for doc in list(cat.documents):
        _unlink(root, doc.storage_rel_path)
    db.delete(cat)
    db.commit()


def delete_instance_files(db: Session, root: Path, instance_id: int) -> None:
    """Remove every stored document file of a workspace (rows go with the workspace cascade)."""
    for doc in db.query(Document).filter(Document.instance_id == instance_id).all():
        _unlink(root, doc.storage_rel_path)


def find_duplicates(db: Session, cat: DocumentCategory, *, sha256: str, original_filename: str) -> str | None:
    q = db.query(Document).filter(Document.category_id == cat.id)
    if q.filter(Document.sha256 == sha256).first():
        return f"A file with the same content is already in {cat.name}."
    if q.filter(Document.original_filename == original_filename).first():
        return f"A file with the same name is already in {cat.name}."
    return None


def save_document(
    db: Session,
    root: Path,
    inst: DatabaseInstance,
    cat: DocumentCategory,
    user_id: int,
    *,
    content: bytes,
    original_filename: str,
    doc_month: str | None,
    source: str | None,
) -> tuple[Document | None, str | None]:
    ok, err = validate_pdf_bytes(content)
    if not ok:
        return None, err
    month = (doc_month or "").strip()[:7]
    if month and not re.match(r"^\d{4}-\d{2}$", month):
        return None, "Month must be YYYY-MM."
    safe_name = sanitize_original_filename(original_filename)
    digest = sha256_hex(content)
    dup = find_duplicates(db, cat, sha256=digest, original_filename=safe_name)
    if dup:
        return None, dup

    stored = f"{uuid.uuid4().hex}.pdf"
    rel = f"documents/{inst.id}/{stored}"
    dest = root / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        dest.write_bytes(content)
    except OSError as exc:
        log.exception("document write failed")
        return None, f"Could not save file: {exc}"

    row = Document(
        instance_id=inst.id,
        category_id=cat.id,
        owner_id=user_id,
        original_filename=safe_name,
        stored_filename=stored,
        doc_month=month or None,
        source=(source or "").strip()[:120] or None,
        file_size=len(content),
        sha256=digest,
        storage_rel_path=rel,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row, None


def rename_document(db: Session, row: Document, new_name: str) -> str | None:
    safe = sanitize_display_filename(new_name)
    if not safe:
        return "Please enter a file name."
    if safe == row.original_filename:
        return None
    clash = (
        db.query(Document)
        .filter(Document.category_id == row.category_id, Document.original_filename == safe, Document.id != row.id)
        .first()
    )
    if clash:
        return "Another file in this category already has that name."
    row.original_filename = safe
    db.commit()
    return None


def move_document(db: Session, row: Document, cat: DocumentCategory) -> str | None:
    """Put a document in another category of the same workspace (the PDF itself is untouched)."""
    if cat.instance_id != row.instance_id:
        return "Category not found."
    if cat.id == row.category_id:
        return None
    q = db.query(Document).filter(Document.category_id == cat.id, Document.id != row.id)
    if q.filter(Document.original_filename == row.original_filename).first():
        return f"{cat.name} already has a file called {row.original_filename}. Rename one of them first."
    if q.filter(Document.sha256 == row.sha256).first():
        return f"{cat.name} already has this same file."
    row.category_id = cat.id
    db.commit()
    db.refresh(row)
    return None


def delete_document(db: Session, root: Path, row: Document) -> None:
    _unlink(root, row.storage_rel_path)
    db.delete(row)
    db.commit()


SPENDING_REPORT_CATEGORY = "Relatórios de gastos"
SPENDING_REPORT_PREFIX = "Relatorio_Gastos_"


def spending_report_category(db: Session, instance_id: int) -> DocumentCategory:
    """Where generated spending reports go: the category that already holds Relatorio_Gastos_* files,
    else one named SPENDING_REPORT_CATEGORY (created if missing)."""
    hit = (
        db.query(Document)
        .filter(Document.instance_id == instance_id, Document.original_filename.like(SPENDING_REPORT_PREFIX + "%"))
        .order_by(Document.created_at.desc())
        .first()
    )
    if hit:
        return hit.category
    for cat in list_categories(db, instance_id):
        if cat.name.casefold() == SPENDING_REPORT_CATEGORY.casefold():
            return cat
    cat = DocumentCategory(instance_id=instance_id, name=SPENDING_REPORT_CATEGORY)
    db.add(cat)
    db.commit()
    db.refresh(cat)
    return cat


def suggested_report_category(
    db: Session, instance_id: int, filename_prefix: str, bank_name: str | None = None
) -> DocumentCategory | None:
    """Category to pre-select in the "Report" popup: the one that already holds reports with the
    same name prefix (e.g. ``Relatorio_Revolut_``), else one whose name mentions the bank, else
    the spending-reports category if it exists. None if nothing fits (the popup then asks)."""
    hit = (
        db.query(Document)
        .filter(Document.instance_id == instance_id, Document.original_filename.like(filename_prefix + "%"))
        .order_by(Document.created_at.desc())
        .first()
    )
    if hit:
        return hit.category
    cats = list_categories(db, instance_id)
    if bank_name:
        from .banks import fold

        b = fold(bank_name)
        for c in cats:
            if b and b in fold(c.name):
                return c
    if filename_prefix == SPENDING_REPORT_PREFIX:
        hit = (
            db.query(Document)
            .filter(Document.instance_id == instance_id, Document.original_filename.like(SPENDING_REPORT_PREFIX + "%"))
            .first()
        )
        if hit:
            return hit.category
    for c in cats:
        if c.name.casefold() == SPENDING_REPORT_CATEGORY.casefold():
            return c
    return None


def save_generated_report(
    db: Session,
    root: Path,
    inst: DatabaseInstance,
    user_id: int,
    *,
    content: bytes,
    filename: str,
    doc_month: str | None,
    source: str,
    category: DocumentCategory | None = None,
) -> tuple[Document | None, bool, str | None]:
    """Store a generated report in Other documents. Returns (document, created, error).

    ``category``: where the user chose to put it; None -> spending_report_category().

    Same content already stored -> that document (created=False). Same name but different content
    (e.g. regenerated after changing category rules) -> saved as ``<name>_v2.pdf``, ``_v3``… so an
    older or hand-edited report is never overwritten.
    """
    cat = category or spending_report_category(db, inst.id)
    digest = sha256_hex(content)
    same = db.query(Document).filter(Document.category_id == cat.id, Document.sha256 == digest).first()
    if same:
        return same, False, None
    stem = sanitize_original_filename(filename)[:-4]
    name, n = f"{stem}.pdf", 1
    taken = {d.original_filename for d in db.query(Document).filter(Document.category_id == cat.id).all()}
    while name in taken:
        n += 1
        name = f"{stem}_v{n}.pdf"
    row, err = save_document(db, root, inst, cat, user_id, content=content, original_filename=name,
                             doc_month=doc_month, source=source)
    return row, bool(row), err


def zip_name(name: str) -> str:
    """Safe name for a .zip / folder made from a category name."""
    base = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", (name or "").strip()).strip(" .")
    return base or "documents"


def build_zip(root: Path, files: list[tuple[str, str]]) -> bytes:
    """ZIP of ``(filename, storage_rel_path)`` pairs. Missing files are skipped and names made
    unique (``x.pdf``, ``x (2).pdf``) so nothing is overwritten inside the archive. PDFs are
    already compressed, so they're stored as-is."""
    buf = BytesIO()
    used: set[str] = set()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        for name, rel in files:
            path = root / rel
            if not path.is_file():
                log.warning("zip: missing file %s", rel)
                continue
            name = Path(name or path.name).name or path.name
            stem, ext = (name[:-4], ".pdf") if name.lower().endswith(".pdf") else (name, "")
            out, n = name, 1
            while out.lower() in used:
                n += 1
                out = f"{stem} ({n}){ext}"
            used.add(out.lower())
            zf.write(path, out)
    return buf.getvalue()
