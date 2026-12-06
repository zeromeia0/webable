"""Routes — Bank statements and document folders (upload, download, rename, delete)."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.db import get_db
from app.services import (
    bank_balance_link,
    bank_statement_service,
    document_service,
    export_naming,
    statement_reports,
)
from app.web.common import (
    ROOT,
    _doc_json,
    _require_doc_category,
    _require_document,
    log,
    read_upload_capped,
    require_instance,
    require_user,
)

router = APIRouter()


@router.post("/instances/{instance_id}/bank-statements/upload")
async def bank_statement_upload(
    instance_id: int,
    request: Request,
    db: Session = Depends(get_db),
    file: UploadFile = File(...),
    statement_month: str = Form(""),
    bank_name: str | None = Form(None),
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="create")
    if not file.filename or not str(file.filename).lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF uploads are allowed.")
    content = await read_upload_capped(file)
    row, err = bank_statement_service.save_statement(
        db,
        ROOT,
        inst,
        user.id,
        content=content,
        original_filename=file.filename,
        statement_month=statement_month,
        bank_name=bank_name,
    )
    if err or not row:
        log.warning("bank statement upload rejected: %s", err)
        raise HTTPException(status_code=400, detail=err or "Upload failed")
    await run_in_threadpool(bank_balance_link.safe_sync, db, ROOT, inst)
    return JSONResponse(
        {
            "id": row.id,
            "statement_month": row.statement_month,
            "filename": row.original_filename,
            "detection": getattr(row, "detection", None),
        }
    )


@router.get("/instances/{instance_id}/bank-statements/download")
def bank_statements_download_all(instance_id: int, request: Request, db: Session = Depends(get_db)):
    """Every bank statement in the workspace as one ZIP."""
    user = require_user(request, db)
    require_instance(db, user, instance_id)
    rows = bank_statement_service.list_for_instance(db, instance_id)
    data = document_service.build_zip(ROOT, [(r.original_filename, r.storage_rel_path) for r in rows])
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": export_naming.content_disposition("Bank statements.zip")},
    )


@router.get("/instances/{instance_id}/bank-statements/{statement_id}/file")
def bank_statement_download(
    instance_id: int, statement_id: int, request: Request, download: bool = False, db: Session = Depends(get_db)
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    row = bank_statement_service.get_owned(db, user.id, statement_id)
    if not row or row.instance_id != instance_id:
        raise HTTPException(status_code=404)
    path = ROOT / row.storage_rel_path
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File missing")
    # Keep the same name the user uploaded (and sees in the Reports list).
    fname = row.original_filename or export_naming.workspace_filename(
        inst, "Bank-Statement", "pdf", month=row.statement_month
    )
    return FileResponse(
        path,
        media_type="application/pdf",
        headers={"Content-Disposition": export_naming.content_disposition(fname, inline=not download)},
    )


@router.post("/instances/{instance_id}/bank-statements/{statement_id}/report")
async def bank_statement_report(instance_id: int, statement_id: int, request: Request, db: Session = Depends(get_db)):
    """Report (PDF) for an uploaded statement, using the statement's bank, saved to Other documents.

    Body (optional JSON): ``{"category_id": 3}`` to save it in that category, or
    ``{"new_category": "Revolut"}`` to create one; nothing -> the usual reports category."""
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="create")
    try:
        body = await request.json()
    except ValueError:  # no / non-JSON body
        body = None
    body = body if isinstance(body, dict) else {}
    target_cat = None
    if body.get("new_category"):
        target_cat, cat_err = document_service.create_category(db, instance_id, str(body["new_category"]))
        if cat_err or not target_cat:
            raise HTTPException(status_code=400, detail=cat_err or "Could not create the category.")
    elif body.get("category_id") not in (None, ""):
        try:
            target_cat = _require_doc_category(db, instance_id, int(body["category_id"]))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="Invalid category.") from exc
    row = bank_statement_service.get_owned(db, user.id, statement_id)
    if not row or row.instance_id != instance_id:
        raise HTTPException(status_code=404, detail="Statement not found.")
    rb = statement_reports.get_bank(row.bank_name) or (
        None if row.bank_name else statement_reports.detect_bank(row.text_excerpt)
    )
    if not rb:
        supported = ", ".join(f"{b.code} - {b.name}" for b in statement_reports.BANKS)
        if row.bank_name:
            msg = f"Reports for {row.bank_name} statements aren't supported yet (only {supported})."
        else:
            msg = f"This statement has no bank set. Reports work for: {supported}."
        raise HTTPException(status_code=400, detail=msg)
    path = ROOT / row.storage_rel_path
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Statement file missing.")
    try:
        rep = await run_in_threadpool(statement_reports.generate_report, rb.code, path.read_bytes())
    except statement_reports.StatementParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="PDF export needs optional packages: pip install reportlab matplotlib pypdf",
        ) from exc
    for w in rep.warnings:
        log.warning("spending report (%s, statement %s): %s", rb.code, row.id, w)
    doc, created, err = document_service.save_generated_report(
        db, ROOT, inst, user.id,
        content=rep.pdf, filename=rep.filename, doc_month=row.statement_month, source=f"Webable · {rb.code}",
        category=target_cat,
    )
    if err or not doc:
        raise HTTPException(status_code=400, detail=err or "Could not save the report.")
    return JSONResponse({
        "document_id": doc.id,
        "category_id": doc.category_id,
        "category": doc.category.name,
        "filename": doc.original_filename,
        "created": created,
        "view_url": f"/instances/{instance_id}/documents/{doc.id}/file",
    })


@router.delete("/instances/{instance_id}/bank-statements/{statement_id}")
def bank_statement_delete(instance_id: int, statement_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="delete")
    row = bank_statement_service.get_owned(db, user.id, statement_id)
    if not row or row.instance_id != instance_id:
        raise HTTPException(status_code=404)
    bank_statement_service.delete_statement(db, ROOT, row)
    bank_balance_link.safe_sync(db, ROOT, inst)
    return JSONResponse({"deleted": True})


@router.patch("/instances/{instance_id}/bank-statements/{statement_id}")
async def bank_statement_rename(instance_id: int, statement_id: int, request: Request, db: Session = Depends(get_db)):
    """Rename the file (display/download name only — the stored PDF is untouched)."""
    user = require_user(request, db)
    require_instance(db, user, instance_id, action="edit")
    row = bank_statement_service.get_owned(db, user.id, statement_id)
    if not row or row.instance_id != instance_id:
        raise HTTPException(status_code=404)
    body = await request.json()
    err = bank_statement_service.rename_statement(db, row, str((body or {}).get("filename") or ""))
    if err:
        raise HTTPException(status_code=400, detail=err)
    return JSONResponse({"id": row.id, "filename": row.original_filename})


@router.get("/instances/{instance_id}/document-categories")
def document_categories_list(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    return JSONResponse(
        {
            "items": [
                {"id": c.id, "name": c.name, "documents": [_doc_json(d) for d in document_service.list_documents(db, c.id)]}
                for c in document_service.list_categories(db, inst.id)
            ]
        }
    )


@router.post("/instances/{instance_id}/document-categories")
async def document_category_create(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="create")
    body = await request.json()
    cat, err = document_service.create_category(db, inst.id, str((body or {}).get("name") or ""))
    if err or not cat:
        raise HTTPException(status_code=400, detail=err or "Could not create category.")
    return JSONResponse({"id": cat.id, "name": cat.name})


@router.patch("/instances/{instance_id}/document-categories/{category_id}")
async def document_category_rename(instance_id: int, category_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    require_instance(db, user, instance_id, action="edit")
    cat = _require_doc_category(db, instance_id, category_id)
    body = await request.json()
    err = document_service.rename_category(db, cat, str((body or {}).get("name") or ""))
    if err:
        raise HTTPException(status_code=400, detail=err)
    return JSONResponse({"id": cat.id, "name": cat.name})


@router.post("/instances/{instance_id}/document-categories/order")
async def document_categories_reorder(instance_id: int, request: Request, db: Session = Depends(get_db)):
    """Save the order of the category cards: {"ids": [top, …, bottom]}."""
    user = require_user(request, db)
    require_instance(db, user, instance_id, action="edit")
    body = await request.json()
    try:
        ids = [int(i) for i in (body or {}).get("ids") or []]
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Invalid order.") from exc
    err = document_service.reorder_categories(db, instance_id, ids)
    if err:
        raise HTTPException(status_code=400, detail=err)
    return JSONResponse({"ids": [c.id for c in document_service.list_categories(db, instance_id)]})


@router.post("/instances/{instance_id}/document-categories/{category_id}/collapse")
async def document_category_collapse(instance_id: int, category_id: int, request: Request, db: Session = Depends(get_db)):
    """Fold / unfold a category card: {"collapsed": true|false}."""
    user = require_user(request, db)
    require_instance(db, user, instance_id)
    cat = _require_doc_category(db, instance_id, category_id)
    body = await request.json()
    document_service.set_collapsed(db, cat, bool((body or {}).get("collapsed")))
    return JSONResponse({"id": cat.id, "collapsed": cat.collapsed})


@router.delete("/instances/{instance_id}/document-categories/{category_id}")
def document_category_delete(instance_id: int, category_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    require_instance(db, user, instance_id, action="delete")
    cat = _require_doc_category(db, instance_id, category_id)
    document_service.delete_category(db, ROOT, cat)
    return JSONResponse({"deleted": True})


@router.post("/instances/{instance_id}/document-categories/{category_id}/upload")
async def document_upload(
    instance_id: int,
    category_id: int,
    request: Request,
    db: Session = Depends(get_db),
    file: UploadFile = File(...),
    doc_month: str = Form(""),
    source: str | None = Form(None),
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="create")
    cat = _require_doc_category(db, instance_id, category_id)
    if not file.filename or not str(file.filename).lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF uploads are allowed.")
    content = await read_upload_capped(file)
    row, err = document_service.save_document(
        db, ROOT, inst, cat, user.id, content=content, original_filename=file.filename, doc_month=doc_month, source=source
    )
    if err or not row:
        log.warning("document upload rejected: %s", err)
        raise HTTPException(status_code=400, detail=err or "Upload failed")
    return JSONResponse(_doc_json(row))


@router.get("/instances/{instance_id}/document-categories/{category_id}/download")
def document_category_download(instance_id: int, category_id: int, request: Request, db: Session = Depends(get_db)):
    """Every PDF in a category as one ZIP named after the category."""
    user = require_user(request, db)
    require_instance(db, user, instance_id)
    cat = _require_doc_category(db, instance_id, category_id)
    docs = document_service.list_documents(db, cat.id)
    data = document_service.build_zip(ROOT, [(d.original_filename, d.storage_rel_path) for d in docs])
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": export_naming.content_disposition(document_service.zip_name(cat.name) + ".zip")},
    )


@router.get("/instances/{instance_id}/documents/{document_id}/file")
def document_download(
    instance_id: int, document_id: int, request: Request, download: bool = False, db: Session = Depends(get_db)
):
    user = require_user(request, db)
    require_instance(db, user, instance_id)
    row = _require_document(db, instance_id, document_id)
    path = ROOT / row.storage_rel_path
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File missing")
    fname = row.original_filename or f"Document-{row.id}.pdf"
    return FileResponse(
        path,
        media_type="application/pdf",
        headers={"Content-Disposition": export_naming.content_disposition(fname, inline=not download)},
    )


@router.patch("/instances/{instance_id}/documents/{document_id}")
async def document_rename(instance_id: int, document_id: int, request: Request, db: Session = Depends(get_db)):
    """Rename the file and/or move it to another category ({"filename": …, "category_id": …}).
    Only the name/category change — the stored PDF is untouched."""
    user = require_user(request, db)
    require_instance(db, user, instance_id, action="edit")
    row = _require_document(db, instance_id, document_id)
    body = await request.json()
    body = body if isinstance(body, dict) else {}
    if body.get("category_id") not in (None, ""):
        try:
            cat = _require_doc_category(db, instance_id, int(body["category_id"]))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="Invalid category.") from exc
        err = document_service.move_document(db, row, cat)
        if err:
            raise HTTPException(status_code=400, detail=err)
    if "filename" in body:
        err = document_service.rename_document(db, row, str(body.get("filename") or ""))
        if err:
            raise HTTPException(status_code=400, detail=err)
    return JSONResponse(_doc_json(row))


@router.delete("/instances/{instance_id}/documents/{document_id}")
def document_delete(instance_id: int, document_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    require_instance(db, user, instance_id, action="delete")
    row = _require_document(db, instance_id, document_id)
    document_service.delete_document(db, ROOT, row)
    return JSONResponse({"deleted": True})


@router.get("/instances/{instance_id}/bank-statements")
def bank_statements_list(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    rows = bank_statement_service.list_for_instance(db, inst.id)
    return JSONResponse(
        {
            "items": [
                {
                    "id": r.id,
                    "statement_month": r.statement_month,
                    "bank_name": r.bank_name,
                    "filename": r.original_filename,
                    "uploaded_at": r.created_at.isoformat() + "Z" if r.created_at else None,
                    "file_size": r.file_size,
                }
                for r in rows
            ]
        }
    )
