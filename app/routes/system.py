"""Routes — Server endpoints: health checks, build info, exchange rates, restart and update controls."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth import current_user
from app.db import SessionLocal, get_db
from app.services import (
    build_info,
    currency_service,
    market_data_service,
    release_build_service,
    safe_updater,
    server_restart_service,
    update_orchestration,
    update_service,
)
from app.web.common import (
    ROOT,
    log,
    require_admin,
    require_user,
)

router = APIRouter()


@router.get("/api/currency/rates")
def api_currency_rates():
    currency_service.ensure_fresh_rates(ROOT)
    return JSONResponse(currency_service.rates_public_dict(ROOT))


@router.get("/api/build-info")
def api_build_info():
    """Public build identity (version, commit) for post-image-update UX and ops probes."""
    return JSONResponse(build_info.build_info_dict())


@router.post("/api/server/restart")
def api_server_restart(request: Request, db: Session = Depends(get_db)):
    """Ask the host-side restart helper to rebuild and restart the Docker deployment."""
    user = require_admin(request, db)
    if not server_restart_service.watcher_online():
        raise HTTPException(
            status_code=503,
            detail="The restart helper isn't running on the host. Install it once with: sudo make install-restart-helper",
        )
    st = server_restart_service.request_restart(user.username)
    log.info("server restart requested by %s (queued=%s, helper_online=%s)", user.username, st["queued"], st["watcher_online"])
    return JSONResponse(st)


@router.get("/api/server/restart/status")
def api_server_restart_status(request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    return JSONResponse(server_restart_service.status())


@router.post("/api/release/build")
def api_release_build(request: Request, db: Session = Depends(get_db)):
    """generate_exe: queue a Windows installer build in the VM + GitHub release (admin only)."""
    user = require_admin(request, db)
    if not release_build_service.helper_online():
        raise HTTPException(
            status_code=503,
            detail="The release helper isn't running on this computer. Install it once with: make install-release-helper",
        )
    st = release_build_service.request_build(user.username)
    log.info("release build requested by %s (queued=%s)", user.username, st["queued"])
    return JSONResponse(st)


@router.get("/api/release/status")
def api_release_status(request: Request, db: Session = Depends(get_db)):
    require_admin(request, db)
    return JSONResponse(release_build_service.status())


@router.get("/api/update/status")
def api_update_status(refresh: bool = False):
    """GitHub comparison + orchestration progress + deployment capabilities."""
    st = update_service.get_cached_status(force_refresh=refresh)
    out = st.as_dict()
    out["orchestration"] = update_orchestration.orchestration_public_dict()
    out["capabilities"] = build_info.live_capabilities_dict()
    return JSONResponse(out)


@router.post("/api/update/start")
async def api_update_start(request: Request, db: Session = Depends(get_db)):
    """Begin one-click update (git or compose) when supported. Admin only."""
    user = current_user(request, db)
    if not user:
        return JSONResponse(
            {"success": False, "message": "Sign in to run updates on this server.", "auth_required": True},
            status_code=401,
        )
    if not user.is_admin:
        return JSONResponse({"success": False, "message": "Only the owner account can install updates."}, status_code=403)
    sr = update_orchestration.start_update_thread(user_present=True)
    if not sr.accepted:
        code = 429 if "wait" in (sr.message or "").lower() else 400
        return JSONResponse({"success": False, "message": sr.message}, status_code=code)
    return JSONResponse({"success": True, "run_id": sr.run_id, "message": sr.message, "async_started": True})


@router.post("/api/update/got-it")
async def api_update_got_it(request: Request, db: Session = Depends(get_db)):
    """
    Acknowledge release notes, or start the same async update job as POST /api/update/start
    when WEBABLE_AUTO_UPDATE is enabled in git mode (backward compatible entry point).
    """
    user = current_user(request, db)
    try:
        body = await request.json()
    except ValueError:  # missing or malformed JSON body
        body = {}
    if not isinstance(body, dict):
        body = {}

    force_ack = bool(body.get("force_acknowledge"))
    if force_ack:
        remote = (body.get("remote_sha") or "").strip() or (update_service.get_cached_status().remote_sha or "")
        return JSONResponse({"success": True, "applied": False, "message": "Acknowledged.", "remote_sha": remote})

    st = update_service.get_cached_status()
    remote = (body.get("remote_sha") or st.remote_sha or "").strip()

    caps = build_info.live_capabilities_dict()
    pre_ok, pre_msg = safe_updater.preflight_git_update()

    if not user and not force_ack and st.update_available and caps.get("update_action_supported"):
        return JSONResponse(
            {
                "success": False,
                "applied": False,
                "auth_required": True,
                "message": "Sign in to install updates on this server.",
                "remote_sha": remote,
            },
            status_code=401,
        )

    if user and not user.is_admin and not force_ack and st.update_available and caps.get("update_action_supported"):
        return JSONResponse(
            {"success": False, "applied": False, "message": "Only the owner account can install updates.", "remote_sha": remote},
            status_code=403,
        )

    if user and not force_ack and st.update_available and caps.get("update_action_supported"):
        ok, msg, rid = update_orchestration.try_start_update(user_present=True)
        if ok:
            return JSONResponse(
                {
                    "success": True,
                    "applied": False,
                    "async_started": True,
                    "run_id": rid,
                    "message": msg,
                    "remote_sha": remote,
                }
            )
        log.warning("Update start failed: %s", msg)
        return JSONResponse(
            {
                "success": False,
                "applied": False,
                "message": msg,
                "remote_sha": remote,
            },
            status_code=400,
        )

    if st.auto_update_enabled and not pre_ok and caps.get("deployment_mode") == "git":
        log.info("Update acknowledgement without apply: %s", pre_msg)
    return JSONResponse({"success": True, "applied": False, "message": "Acknowledged.", "remote_sha": remote})


@router.get("/health")
def health():
    return JSONResponse({"status": "ok"})


@router.get("/health/live")
def health_live():
    return JSONResponse({"status": "ok", "service": "webable"})


@router.get("/health/ready")
def health_ready(db: Session = Depends(get_db)):
    try:
        db.scalar(text("SELECT 1"))
        db_ok = True
    except Exception as exc:  # report "degraded" instead of crashing the probe
        log.warning("readiness: database check failed: %s", exc)
        db_ok = False
    store_ok = False
    try:
        d = ROOT / "statements"
        d.mkdir(parents=True, exist_ok=True)
        probe = d / ".write_probe"
        probe.write_text("ok")
        probe.unlink(missing_ok=True)
        store_ok = True
    except OSError:
        store_ok = False
    mdb = SessionLocal()
    mq_ok = True
    try:
        market_data_service.refresh_if_stale(mdb, ROOT)
    except Exception as exc:  # market data is optional (network)
        log.info("readiness: market refresh failed: %s", exc)
        mq_ok = False
    finally:
        mdb.close()
    status = "ready" if db_ok and store_ok else "degraded"
    return JSONResponse(
        {"status": status, "database": db_ok, "statement_storage": store_ok, "market_data": mq_ok},
        status_code=200 if db_ok else 503,
    )
