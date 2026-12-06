"""Routes — Workspaces: create/delete/view, members, invites, sharing and notifications."""

import os

from datetime import datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.auth import current_user
from app.db import get_db
from app.models import (
    BankStatement,
    CategoryBudget,
    DatabaseInstance,
    JobRun,
    MotherInsightEvent,
    Notification,
    User,
    WorkspaceInvite,
    WorkspaceMember,
)
from app.services import (
    ai_service,
    currency_service,
    document_service,
    instance_service,
    net_worth_service,
    notification_service,
    shared_workspace_service,
    tax_service,
    workspace_service,
)
from app.web.common import (
    ROOT,
    _budget_alerts,
    _members_redirect,
    human_job_view,
    humanize_delta,
    log,
    require_instance,
    require_user,
    slugify,
    templates,
    ws_currency,
)

router = APIRouter()


@router.post("/instances/create")
def create_instance(
    request: Request,
    name: str = Form(...),
    currency: str = Form("EUR"),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    clean_name = name.strip()[:120]
    if not clean_name:
        return RedirectResponse("/dashboard?err=workspace_name", status_code=302)
    code = (currency or "EUR").upper().strip()
    if code not in currency_service.SUPPORTED:
        return RedirectResponse("/dashboard?err=workspace_currency", status_code=302)
    tmp = int(datetime.utcnow().timestamp())
    finance_path, logic_path = instance_service.instance_paths(ROOT, user.id, tmp, f"{slugify(clean_name)}_{uuid4().hex[:8]}")
    instance_service.init_finance_db(finance_path)
    instance_service.init_logic_db(logic_path)
    inst = DatabaseInstance(owner_id=user.id, name=clean_name, mode="general", currency=code, finance_db_path=finance_path, logic_db_path=logic_path, last_sync_status="Database created successfully", last_activity_at=datetime.utcnow())
    db.add(inst)
    db.commit()
    db.refresh(inst)
    workspace_service.add_owner_member(db, inst.id, user.id)
    user.active_workspace_id = inst.id
    db.add(user)
    db.commit()
    db.add(MotherInsightEvent(owner_id=user.id, instance_id=inst.id, event_type="create_instance", severity="success", title="Database created successfully", details=f"Workspace '{inst.name}' is ready."))
    db.commit()
    resp = RedirectResponse("/dashboard", status_code=302)
    resp.set_cookie(workspace_service.ACTIVE_WORKSPACE_COOKIE, str(inst.id), httponly=True, samesite="lax")
    return resp


@router.post("/instances/{instance_id}/delete")
def delete_instance(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id, action="delete_workspace")
    inst_name = inst.name
    for st in db.query(BankStatement).filter(BankStatement.instance_id == inst.id).all():
        fp = ROOT / st.storage_rel_path
        try:
            if fp.is_file():
                fp.unlink()
        except OSError:
            log.warning("could not remove statement file %s", fp)
    document_service.delete_instance_files(db, ROOT, inst.id)
    invite_ids = [i.id for i in db.query(WorkspaceInvite.id).filter(WorkspaceInvite.workspace_id == inst.id).all()]
    if invite_ids:
        db.query(Notification).filter(Notification.invite_id.in_(invite_ids)).update(
            {Notification.invite_id: None}, synchronize_session=False
        )
    db.query(Notification).filter(Notification.workspace_id == inst.id).update(
        {Notification.workspace_id: None}, synchronize_session=False
    )
    for u in db.query(User).filter(User.active_workspace_id == inst.id).all():
        u.active_workspace_id = None
        db.add(u)
    db.query(WorkspaceMember).filter(WorkspaceMember.workspace_id == inst.id).delete()
    db.query(WorkspaceInvite).filter(WorkspaceInvite.workspace_id == inst.id).delete()
    # Shared copies outlive their source; members linked to this workspace stop contributing.
    db.query(WorkspaceMember).filter(WorkspaceMember.linked_workspace_id == inst.id).update(
        {WorkspaceMember.linked_workspace_id: None}, synchronize_session=False
    )
    db.query(DatabaseInstance).filter(DatabaseInstance.source_workspace_id == inst.id).update(
        {DatabaseInstance.source_workspace_id: None}, synchronize_session=False
    )
    for p in [inst.finance_db_path, inst.logic_db_path]:
        if p and os.path.exists(p):
            os.remove(p)
    db.delete(inst)
    db.commit()
    db.add(MotherInsightEvent(owner_id=user.id, instance_id=None, event_type="delete_instance", severity="info", title="Database removed successfully", details=f"Workspace '{inst_name}' was deleted."))
    db.commit()
    return RedirectResponse("/dashboard", status_code=302)


@router.get("/instances/{instance_id}", response_class=HTMLResponse)
def instance_view(instance_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)
    jobs = db.query(JobRun).filter(JobRun.instance_id == inst.id).order_by(JobRun.started_at.desc()).limit(20).all()
    jobs_view = [human_job_view(job, user.enable_iefp_mode) for job in jobs]
    latest_output = jobs_view[0] if jobs_view else {
        "icon": "🕒", "badge": "Waiting", "badge_class": "bg-slate-600/30 text-slate-200 border-slate-500/40", "title": "Waiting for execution", "subtitle": "Run an action to see financial output.", "cards": [], "sections": [{"title": "Next steps", "items": ["Add income, expense, or transactions.", "Run a monthly calculation or a multi-month database calculation."]}], "bars": [], "recommendation": "Start by adding your monthly income and expenses.", "duration": None, "technical_logs": "", "job_type": None, "projection_series": None,
    }
    state_summary = {"ready": "Database created successfully" if not jobs else inst.last_sync_status, "updated": humanize_delta(inst.last_activity_at), "health": inst.health_status}
    finance_items = instance_service.list_finance_items(inst.finance_db_path)
    ai_job = next((j for j in jobs if j.job_type == "ai_chat"), None)
    ai_answer = ai_service.render_ai_answer(ai_job.technical_logs if ai_job else "")
    msg = request.query_params.get("msg", "")
    instances = workspace_service.list_user_workspaces(db, user)
    now_m = datetime.utcnow().strftime("%Y-%m")
    budgets = db.query(CategoryBudget).filter(CategoryBudget.instance_id == inst.id).all()
    budget_alerts = _budget_alerts(db, inst, now_m)
    membership = workspace_service.get_membership(db, user.id, inst.id)
    workspace_role = membership.role if membership else "viewer"
    roles = workspace_service.membership_map(db, user)
    move_targets = [
        w for w in workspace_service.list_user_workspaces(db, user, include_shared=True)
        if w.id != inst.id and ws_currency(w) == ws_currency(inst) and workspace_service.role_allows(roles.get(w.id), "create")
    ]
    return templates.TemplateResponse(request=request, name="instance.html", context={
        "request": request,
        "user": user,
        "instance": inst,
        "balances": net_worth_service.get_balances(inst.finance_db_path),
        "tax_rules": tax_service.list_rules(inst.finance_db_path),
        "tax_assignments": tax_service.assignments(inst.finance_db_path),
        "instances": instances,
        "workspace_for_nav": inst,
        "workspace_role": workspace_role,
        "can_write": workspace_service.role_allows(workspace_role, "write"),
        "move_targets": move_targets,
        "workspace_currency": ws_currency(inst),
        "err": request.query_params.get("err", ""),
        "nav_active": None,
        "state_summary": state_summary,
        "latest_output": latest_output,
        "jobs_view": jobs_view,
        "finance_items": finance_items,
        "ai_answer": ai_answer,
        "msg": msg,
        "show_iefp": bool(user.enable_iefp_mode),
        "oneoff_categories": list(instance_service.ONEOFF_CATEGORIES),
        "show_back_to_dashboard": True,
        "category_budgets": budgets,
        "budget_alerts": budget_alerts,
        "current_month": now_m,
    })


@router.post("/workspaces/{workspace_id}/switch")
def switch_workspace(workspace_id: int, request: Request, db: Session = Depends(get_db), next_url: str = Form("/dashboard")):
    user = require_user(request, db)
    require_instance(db, user, workspace_id)
    safe_next = next_url if next_url.startswith("/") and not next_url.startswith("//") else "/dashboard"
    resp = RedirectResponse(safe_next, status_code=302)
    workspace_service.set_active_workspace(resp, db, user, workspace_id)
    return resp


@router.get("/workspaces/{workspace_id}/members", response_class=HTMLResponse)
def workspace_members_page(workspace_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst, membership = workspace_service.require_workspace(db, user, workspace_id, "read")
    members = (
        db.query(WorkspaceMember, User)
        .join(User, User.id == WorkspaceMember.user_id)
        .filter(WorkspaceMember.workspace_id == workspace_id)
        .order_by(WorkspaceMember.created_at.asc())
        .all()
    )
    pending_invites = workspace_service.pending_invites_for_workspace(db, workspace_id)
    recent_invites = (
        db.query(WorkspaceInvite)
        .filter(WorkspaceInvite.workspace_id == workspace_id, WorkspaceInvite.status != "pending")
        .order_by(WorkspaceInvite.created_at.desc())
        .limit(10)
        .all()
    )
    instances = workspace_service.list_user_workspaces(db, user)
    is_shared = shared_workspace_service.is_shared(inst)
    shared_ctx: dict = {"is_shared": is_shared, "shared_workspaces": workspace_service.list_shared_workspaces(db, user)}
    if is_shared:
        source = (
            db.query(DatabaseInstance).filter(DatabaseInstance.id == inst.source_workspace_id).first()
            if inst.source_workspace_id
            else None
        )
        contributions = shared_workspace_service.member_contributions(db, inst)
        shared_ctx.update(
            {
                "source_workspace": source if source and workspace_service.get_membership(db, user.id, source.id) else None,
                "contributions": contributions,
                "combined_income": round(sum(c["monthly_income"] for c in contributions.values()), 2),
                "linkable_workspaces": shared_workspace_service.linkable_workspaces(db, user, inst),
                "my_link_id": membership.linked_workspace_id,
                "can_edit_settings": workspace_service.role_allows(membership.role, "invite"),
            }
        )
    else:
        copy = shared_workspace_service.find_shared_copy(db, inst)
        shared_ctx["shared_copy"] = copy if copy and workspace_service.get_membership(db, user.id, copy.id) else None
        shared_ctx["can_share"] = workspace_service.role_allows(membership.role, "delete_workspace")
    return templates.TemplateResponse(
        request=request,
        name="workspace_members.html",
        context={
            "request": request,
            "user": user,
            "instance": inst,
            "instances": instances,
            "workspace_for_nav": inst,
            "nav_active": "members",
            "show_back_to_dashboard": True,
            "members": [{"member": m, "user": u} for m, u in members],
            "pending_invites": pending_invites,
            "recent_invites": recent_invites,
            "workspace_role": membership.role,
            "is_owner": inst.owner_id == user.id,
            "can_invite": workspace_service.role_allows(membership.role, "invite"),
            "can_manage": workspace_service.role_allows(membership.role, "remove_member"),
            "msg": request.query_params.get("msg", ""),
            "err": request.query_params.get("err", ""),
            "currency": ws_currency(inst),
            **shared_ctx,
        },
    )


@router.post("/workspaces/{workspace_id}/invite")
def workspace_invite(
    workspace_id: int,
    request: Request,
    username: str = Form(...),
    role: str = Form("member"),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    workspace_service.require_workspace(db, user, workspace_id, "invite")  # 403/404 for unauthorized callers
    try:
        invite = workspace_service.create_username_invite(db, workspace_id, username, role, user, root=ROOT)
    except HTTPException as exc:
        db.rollback()
        return _members_redirect(workspace_id, err=str(exc.detail))
    db.commit()
    if invite.workspace_id != workspace_id:
        shared = db.query(DatabaseInstance).filter(DatabaseInstance.id == invite.workspace_id).first()
        return _members_redirect(
            invite.workspace_id,
            msg=f'Invitation sent to {invite.email}. They will join "{shared.name}", a shared copy of this workspace; your personal workspace stays private.',
        )
    return _members_redirect(workspace_id, msg=f"Invitation sent to {invite.email}.")


@router.post("/workspaces/{workspace_id}/link")
def workspace_set_link(
    workspace_id: int,
    request: Request,
    linked_workspace_id: str = Form(""),
    db: Session = Depends(get_db),
):
    """Choose which of your own workspaces contributes income to a shared workspace."""
    user = require_user(request, db)
    inst, _m = workspace_service.require_workspace(db, user, workspace_id, "read")
    if not shared_workspace_service.is_shared(inst):
        return _members_redirect(workspace_id, err="Only shared workspaces use linked workspaces.")
    raw = (linked_workspace_id or "").strip()
    try:
        target = int(raw) if raw else None
        shared_workspace_service.set_member_link(db, inst, user, target)
        shared_workspace_service.sync_shared_workspace(db, inst)
    except ValueError:
        return _members_redirect(workspace_id, err="Invalid workspace.")
    except HTTPException as exc:
        db.rollback()
        return _members_redirect(workspace_id, err=str(exc.detail))
    db.commit()
    return _members_redirect(workspace_id, msg="Your linked workspace was updated." if target else "You no longer contribute income here.")


@router.post("/workspaces/{workspace_id}/shared-settings")
def workspace_shared_settings(
    workspace_id: int,
    request: Request,
    include_member_expenses: str = Form(""),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    inst, _m = workspace_service.require_workspace(db, user, workspace_id, "invite")
    if not shared_workspace_service.is_shared(inst):
        return _members_redirect(workspace_id, err="Only shared workspaces have these settings.")
    inst.include_member_expenses = bool(include_member_expenses)
    db.add(inst)
    db.commit()
    shared_workspace_service.sync_shared_workspace(db, inst)
    return _members_redirect(
        workspace_id,
        msg="Members' expenses are now included." if inst.include_member_expenses else "Members' expenses are no longer included; add shared expenses manually.",
    )


@router.post("/workspaces/{workspace_id}/invites/{invite_id}/cancel")
def workspace_invite_cancel(workspace_id: int, invite_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    workspace_service.require_workspace(db, user, workspace_id, "invite")
    try:
        workspace_service.cancel_invite(db, user, workspace_id, invite_id)
    except HTTPException as exc:
        db.rollback()
        return _members_redirect(workspace_id, err=str(exc.detail))
    db.commit()
    return _members_redirect(workspace_id, msg="Invitation cancelled.")


@router.post("/workspaces/{workspace_id}/members/{member_user_id}/remove")
def workspace_remove_member(workspace_id: int, member_user_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    workspace_service.require_workspace(db, user, workspace_id, "remove_member")
    try:
        workspace_service.remove_member(db, workspace_id, member_user_id, user)
    except HTTPException as exc:
        db.rollback()
        return _members_redirect(workspace_id, err=str(exc.detail))
    return _members_redirect(workspace_id, msg="Member removed.")


@router.post("/workspaces/{workspace_id}/leave")
def workspace_leave(workspace_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    try:
        workspace_service.leave_workspace(db, user, workspace_id)
    except HTTPException as exc:
        db.rollback()
        return _members_redirect(workspace_id, err=str(exc.detail))
    resp = RedirectResponse("/dashboard", status_code=302)
    resp.delete_cookie(workspace_service.ACTIVE_WORKSPACE_COOKIE)
    return resp


@router.get("/api/users/search")
def api_users_search(request: Request, q: str = "", db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return JSONResponse({"error": "auth_required"}, status_code=401)
    return JSONResponse({"usernames": workspace_service.search_usernames(db, user, q)})


@router.get("/api/notifications")
def api_notifications(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return JSONResponse({"error": "auth_required"}, status_code=401)
    rows = notification_service.list_for_user(db, user)
    return JSONResponse(
        {
            "unread": notification_service.unread_count(db, user),
            "items": [notification_service.serialize(db, r) for r in rows],
        }
    )


@router.post("/api/notifications/{notification_id}/read")
def api_notification_read(notification_id: int, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    if not notification_service.mark_read(db, user, notification_id):
        return JSONResponse({"ok": False}, status_code=404)
    db.commit()
    return JSONResponse({"ok": True, "unread": notification_service.unread_count(db, user)})


@router.post("/api/notifications/read-all")
def api_notifications_read_all(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    notification_service.mark_all_read(db, user)
    db.commit()
    return JSONResponse({"ok": True, "unread": 0})


@router.post("/api/invites/{invite_id}/{decision}")
def api_invite_respond(invite_id: int, decision: str, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    if decision not in ("accept", "decline"):
        raise HTTPException(status_code=404)
    try:
        inst = workspace_service.respond_to_invite(db, user, invite_id, accept=decision == "accept")
    except HTTPException as exc:
        db.commit()  # persist status changes such as expiry
        return JSONResponse({"ok": False, "error": str(exc.detail)}, status_code=exc.status_code)
    db.commit()
    body = {"ok": True, "decision": decision, "unread": notification_service.unread_count(db, user)}
    if decision == "accept":
        body["workspace_id"] = inst.id
        body["redirect"] = f"/workspaces/{inst.id}/members"
    return JSONResponse(body)


@router.get("/invite/{token}", response_class=HTMLResponse)
def invite_accept_page(token: str, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    invite = db.query(WorkspaceInvite).filter(WorkspaceInvite.token == token).first()
    if not invite:
        raise HTTPException(status_code=404, detail="Invite not found.")
    inst = db.query(DatabaseInstance).filter(DatabaseInstance.id == invite.workspace_id).first()
    return templates.TemplateResponse(
        request=request,
        name="invite_accept.html",
        context={
            "request": request,
            "user": user,
            "invite": invite,
            "instance": inst,
            "show_back_to_dashboard": False,
        },
    )


@router.post("/invite/{token}/accept")
def invite_accept(token: str, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = workspace_service.accept_invite(db, user, token)
    db.commit()
    if shared_workspace_service.is_shared(inst):
        # Shared workspaces are reached from the Members page, never made the dashboard's active one.
        return RedirectResponse(f"/workspaces/{inst.id}/members", status_code=302)
    resp = RedirectResponse(f"/instances/{inst.id}", status_code=302)
    workspace_service.set_active_workspace(resp, db, user, inst.id)
    return resp


@router.get("/members")
def members_entry(request: Request, db: Session = Depends(get_db)):
    """Members page for users without a personal workspace to navigate from."""
    user = require_user(request, db)
    _instances, primary = workspace_service.resolve_active_workspace(db, user, request)
    target = primary or next(iter(workspace_service.list_shared_workspaces(db, user)), None)
    if not target:
        return RedirectResponse("/dashboard", status_code=302)
    return RedirectResponse(f"/workspaces/{target.id}/members", status_code=302)
