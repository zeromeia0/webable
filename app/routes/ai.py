"""Routes — Optional AI finance chat (Ollama)."""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.auth import current_user
from app.db import get_db
from app.services import ai_service
from app.web.common import (
    require_instance,
    require_user,
    run_job,
)

router = APIRouter()


@router.get("/api/ai/status")
def api_ai_status():
    """Whether optional AI (Ollama) is configured and reachable on this deployment."""
    return JSONResponse(ai_service.ai_status(probe=True))


@router.get("/api/ai/ollama/signin-link")
def api_ai_ollama_signin_link(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return JSONResponse({"error": "auth_required"}, status_code=401)
    out = ai_service.fetch_ollama_signin_link()
    out["instructions"] = ai_service.manual_signin_instructions()
    if out.get("reason") == ai_service.REASON_DISABLED:
        return JSONResponse(out, status_code=503)
    if out.get("signin_url") or out.get("signed_in"):
        return JSONResponse(out)
    return JSONResponse(
        {"error": out.get("error", "Could not generate Ollama signin link."), "instructions": out["instructions"]},
        status_code=503,
    )


@router.post("/ai/global")
def ai_global(request: Request, question: str = Form(...), instance_id: int | None = Form(None), db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return JSONResponse({"error": "auth_required"}, status_code=401)
    context = ai_service.summarize_user_context(db, user, instance_id=instance_id)
    result = ai_service.ask_ollama(question, context)
    if result.ok:
        return JSONResponse({"answer": ai_service.render_ai_answer(result.answer or "")})
    body = result.to_error_json()
    if result.signin_url:
        body["signin_url"] = result.signin_url
    return JSONResponse(body, status_code=503)


@router.post("/instances/{instance_id}/ai-chat")
def ai_chat(instance_id: int, request: Request, question: str = Form(...), db: Session = Depends(get_db)):
    user = require_user(request, db)
    inst = require_instance(db, user, instance_id)

    def _call_ai():
        context = ai_service.summarize_workspace_context(db, user, inst)
        result = ai_service.ask_ollama(question, context)
        answer = ai_service.render_ai_answer(result.answer if result.ok else (result.error or ""))
        return {"question": question, "answer": answer}

    run_job(db, user, inst, "ai_chat", _call_ai)
    return RedirectResponse(f"/instances/{instance_id}", status_code=302)
