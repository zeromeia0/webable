"""Routes — Sign-up, login, logout and password changes."""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.auth import (
    MIN_PASSWORD_LENGTH,
    PUBLICLY_KNOWN_PASSWORDS,
    SESSION_COOKIE,
    current_user,
    hash_password,
    issue_session,
    revoke_all_sessions,
    revoke_session,
    set_session_cookie,
    verify_password,
)
from app.db import get_db
from app.models import User
from app.services import workspace_service
from app.web.common import (
    PASSWORD_PAGE,
    templates,
)

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def home(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if user:
        return RedirectResponse("/dashboard", status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="home.html",
        context={
            "request": request,
            "show_back_to_dashboard": False,
            "is_first_account": db.query(User.id).first() is None,
            "err": request.query_params.get("err", ""),
            "min_password_length": MIN_PASSWORD_LENGTH,
        },
    )


@router.post("/register")
def register(username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    username = username.strip()
    if not username or len(username) > 120:
        return RedirectResponse("/?err=bad_username", status_code=302)
    if len(password) < MIN_PASSWORD_LENGTH:
        return RedirectResponse("/?err=short_password", status_code=302)
    if db.query(User).filter(User.username == username).first():
        return RedirectResponse("/?err=user_exists", status_code=302)
    is_first = db.query(User.id).first() is None
    user = User(username=username, password_hash=hash_password(password), enable_iefp_mode=False, is_admin=is_first)
    db.add(user)
    db.commit()
    db.refresh(user)
    resp = RedirectResponse("/dashboard", status_code=302)
    set_session_cookie(resp, issue_session(db, user))
    instances = workspace_service.list_user_workspaces(db, user)
    if len(instances) == 1:
        resp.set_cookie(workspace_service.ACTIVE_WORKSPACE_COOKIE, str(instances[0].id), httponly=True, samesite="lax")
    return resp


@router.post("/login")
def login(username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == username.strip()).first()
    if not user or not verify_password(password, user.password_hash):
        return RedirectResponse("/?err=invalid_login", status_code=302)
    resp = RedirectResponse(PASSWORD_PAGE if user.must_change_password else "/dashboard", status_code=302)
    set_session_cookie(resp, issue_session(db, user))
    instances = workspace_service.list_user_workspaces(db, user)
    if user.active_workspace_id:
        resp.set_cookie(workspace_service.ACTIVE_WORKSPACE_COOKIE, str(user.active_workspace_id), httponly=True, samesite="lax")
    elif len(instances) == 1:
        resp.set_cookie(workspace_service.ACTIVE_WORKSPACE_COOKIE, str(instances[0].id), httponly=True, samesite="lax")
    return resp


@router.get(PASSWORD_PAGE, response_class=HTMLResponse)
def account_password_page(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/", status_code=302)
    return templates.TemplateResponse(
        request=request,
        name="account_password.html",
        context={
            "request": request,
            "user": user,
            "forced": bool(user.must_change_password),
            "err": request.query_params.get("err", ""),
            "msg": request.query_params.get("msg", ""),
            "min_password_length": MIN_PASSWORD_LENGTH,
            "show_back_to_dashboard": not user.must_change_password,
            "restart_button_available": False,
        },
    )


@router.post(PASSWORD_PAGE)
def account_password_change(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/", status_code=302)
    if not verify_password(current_password, user.password_hash):
        return RedirectResponse(f"{PASSWORD_PAGE}?err=wrong_current", status_code=302)
    if new_password != confirm_password:
        return RedirectResponse(f"{PASSWORD_PAGE}?err=mismatch", status_code=302)
    if len(new_password) < MIN_PASSWORD_LENGTH:
        return RedirectResponse(f"{PASSWORD_PAGE}?err=short", status_code=302)
    if new_password == current_password or new_password in PUBLICLY_KNOWN_PASSWORDS:
        return RedirectResponse(f"{PASSWORD_PAGE}?err=same", status_code=302)
    user.password_hash = hash_password(new_password)
    user.must_change_password = False
    db.commit()
    # Sign out every other browser that had this account open, then start a fresh session here.
    revoke_all_sessions(db, user.id)
    resp = RedirectResponse("/dashboard", status_code=302)
    set_session_cookie(resp, issue_session(db, user))
    return resp


@router.post("/logout")
def logout(request: Request, db: Session = Depends(get_db)):
    revoke_session(db, request.cookies.get(SESSION_COOKIE))
    resp = RedirectResponse("/", status_code=302)
    resp.delete_cookie(SESSION_COOKIE)
    resp.delete_cookie(workspace_service.ACTIVE_WORKSPACE_COOKIE)
    return resp
