"""
Webable FastAPI application: the app object, middleware, startup migrations and router wiring.

Pages and APIs live in ``app/routes/`` (one module per area); helpers they share are in
``app/web/common.py``.
"""

import threading
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.db import Base, SessionLocal, engine
from app.routes import ALL_ROUTERS
from app.services import currency_service, db_safety, market_data_service, update_service
from app.web.common import ROOT, _STATIC_DIR, log


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    currency_service.ensure_fresh_rates(ROOT)
    threading.Thread(target=currency_service.maintenance_loop, args=(ROOT,), daemon=True).start()
    threading.Thread(target=market_data_service.maintenance_loop, args=(ROOT, SessionLocal), daemon=True).start()
    db0 = SessionLocal()
    try:
        market_data_service.refresh_if_stale(db0, ROOT)
    except Exception as exc:  # network is optional; the page shows "unavailable" instead
        log.warning("initial market refresh failed: %s", exc)
    finally:
        db0.close()
    update_service.refresh_cache_background()
    yield


app = FastAPI(title="Webable", version="1.0.0", lifespan=_lifespan)
app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@app.middleware("http")
async def _same_origin_and_headers(request: Request, call_next):
    """
    Block cross-site form/fetch submissions (CSRF): a state-changing request must come from a page
    served by this same host. Browsers always send Origin on cross-origin POSTs, so a request with a
    foreign Origin (or, failing that, a foreign Referer) is refused. Also adds basic hardening headers.
    """
    if request.method in _UNSAFE_METHODS:
        source = request.headers.get("origin") or request.headers.get("referer")
        if source == "null":
            return JSONResponse({"detail": "Cross-origin request blocked."}, status_code=403)
        if source:
            src_host = urlparse(source).netloc.lower()
            hosts = {
                (request.headers.get("host") or "").lower(),
                (request.headers.get("x-forwarded-host") or "").lower(),  # behind a reverse proxy
            } - {""}
            if src_host and hosts and src_host not in hosts:
                log.warning("blocked cross-origin %s %s from %s", request.method, request.url.path, src_host)
                return JSONResponse({"detail": "Cross-origin request blocked."}, status_code=403)
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    return resp


Base.metadata.create_all(bind=engine)
db_safety.run_safe_startup_migrations(engine)

for _router in ALL_ROUTERS:
    app.include_router(_router)
