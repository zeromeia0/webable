"""Routes — Workspace export (.zip) and import."""

from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import export_naming, workspace_export_service, workspace_service
from app.web.common import (
    ROOT,
    download_response,
    log,
    read_upload_capped,
    require_instance,
    require_user,
    slugify,
    templates,
)

router = APIRouter()


@router.get("/instances/{instance_id}/import-export", response_class=HTMLResponse)
def import_export_page(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst, membership = workspace_service.require_workspace(db, user, instance_id, "read")
    instances = workspace_service.list_user_workspaces(db, user)
    return templates.TemplateResponse(
        request=request,
        name="import_export.html",
        context={
            "request": request,
            "user": user,
            "instance": inst,
            "instances": instances,
            "workspace_for_nav": inst,
            "nav_active": "import_export",
            "show_back_to_dashboard": True,
            "workspace_role": membership.role,
            "can_export": workspace_service.role_allows(membership.role, "export"),
            "can_import": workspace_service.role_allows(membership.role, "import"),
        },
    )


@router.get("/instances/{instance_id}/export/workspace.zip")
def export_workspace_zip(
    instance_id: int,
    request: Request,
    include_deleted: bool = False,
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="export")
    zip_bytes = workspace_export_service.build_export_zip(
        db, inst, include_deleted_records=include_deleted
    )
    fname = export_naming.workspace_filename(inst, "Workspace-Backup", "zip")
    return download_response(zip_bytes, "application/zip", fname)


@router.post("/instances/{instance_id}/import/validate")
async def import_validate(instance_id: int, request: Request, file: UploadFile = File(...), db: Session = Depends(get_db)):
    user = require_user(request, db)
    require_instance(db, user, instance_id, action="import")
    data = await read_upload_capped(file, limit=200 * 1024 * 1024)
    try:
        validated = workspace_export_service.validate_import_zip(data)
    except workspace_export_service.ImportValidationError as exc:
        log.warning("import validation failed: %s", exc.technical)
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    except Exception:
        log.exception("import validation error")
        return JSONResponse({"ok": False, "error": "Could not validate import file."}, status_code=400)

    token = uuid4().hex
    staging = ROOT / "import_staging"
    staging.mkdir(parents=True, exist_ok=True)
    staging_path = staging / f"{user.id}_{token}.zip"
    staging_path.write_bytes(data)
    return JSONResponse({"ok": True, "preview": validated["preview"], "staging_token": token})


@router.post("/instances/{instance_id}/import/confirm")
def import_confirm(
    instance_id: int,
    request: Request,
    staging_token: str = Form(...),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    require_instance(db, user, instance_id, action="import")
    staging_path = ROOT / "import_staging" / f"{user.id}_{staging_token}.zip"
    if not staging_path.is_file():
        return RedirectResponse(
            f"/instances/{instance_id}/import-export?err=staging_expired",
            status_code=302,
        )
    data = staging_path.read_bytes()
    try:
        validated = workspace_export_service.validate_import_zip(data)
        new_inst = workspace_export_service.import_as_new_workspace(db, user, ROOT, validated)
        staging_path.unlink(missing_ok=True)
    except workspace_export_service.ImportValidationError as exc:
        log.warning("import confirm failed: %s", exc.technical)
        return RedirectResponse(
            f"/instances/{instance_id}/import-export?err={slugify(str(exc))[:80]}",
            status_code=302,
        )
    except Exception:
        log.exception("import confirm failed")
        return RedirectResponse(
            f"/instances/{instance_id}/import-export?err=import_failed",
            status_code=302,
        )
    resp = RedirectResponse(
        f"/instances/{new_inst.id}/import-export?msg=import_success&new_id={new_inst.id}",
        status_code=302,
    )
    workspace_service.set_active_workspace(resp, db, user, new_inst.id)
    return resp
