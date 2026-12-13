"""Connect, disconnect and manually sync with Google Health."""
from __future__ import annotations

import secrets
from datetime import date as date_cls
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session, select

from app.config import get_settings
from app.db import get_session
from app.deps import is_htmx, templates
from app.models import GooglePendingDelete, GoogleSync, LogEntry
from app.services import google_health
from app.services.google_health import GoogleHealthError, Status

router = APIRouter()

STATE_COOKIE = "google_oauth_state"


def _error_redirect(message: str) -> RedirectResponse:
    return RedirectResponse(f"/google?error={quote(str(message)[:300])}", status_code=303)


def _redirect(request: Request, target: str):
    if is_htmx(request):
        response = HTMLResponse("")
        response.headers["HX-Redirect"] = target
        return response
    return RedirectResponse(target, status_code=303)


@router.get("/google", response_class=HTMLResponse)
def google_page(request: Request, session: Session = Depends(get_session)):
    settings = get_settings()
    status = google_health.get_status(session, settings)
    auth = google_health.get_auth(session)
    failed = session.exec(
        select(LogEntry)
        .where(LogEntry.google_sync == GoogleSync.failed.value)
        .order_by(LogEntry.date.desc())  # type: ignore[attr-defined]
        .limit(20)
    ).all()
    stuck_deletes = session.exec(select(GooglePendingDelete)).all()
    return templates.TemplateResponse(
        "pages/google.html",
        {
            "request": request,
            "status": status,
            "auth": auth,
            "pending": google_health.pending_count(session),
            "failed": failed,
            "stuck_deletes": stuck_deletes,
            "redirect_uri": settings.google_redirect_uri,
            "error": request.query_params.get("error"),
            "connected_now": request.query_params.get("connected") == "1",
        },
    )


@router.get("/google/connect")
def google_connect():
    settings = get_settings()
    if not settings.google_enabled:
        raise HTTPException(400, "Google Health isn't configured")
    state = secrets.token_urlsafe(24)
    response = RedirectResponse(google_health.auth_url(settings, state), status_code=303)
    response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax")
    return response


@router.get("/google/callback")
def google_callback(
    request: Request,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    settings = get_settings()
    if not settings.google_enabled:
        raise HTTPException(400, "Google Health isn't configured")
    params = request.query_params
    expected = request.cookies.get(STATE_COOKIE)
    if not expected or not secrets.compare_digest(expected, params.get("state", "")):
        raise HTTPException(400, "Sign-in session expired or didn't match. Try connecting again.")

    if params.get("error"):
        message = "You cancelled the Google sign-in." if params["error"] == "access_denied" else params["error"]
        response = _error_redirect(message)
    elif not params.get("code"):
        response = _error_redirect("Google didn't send an authorization code.")
    else:
        try:
            google_health.exchange_code(session, settings, params["code"])
        except GoogleHealthError as exc:
            response = _error_redirect(str(exc))
        else:
            background_tasks.add_task(google_health.retry_all)
            response = RedirectResponse("/google?connected=1", status_code=303)
    response.delete_cookie(STATE_COOKIE)
    return response


@router.post("/google/disconnect")
def google_disconnect(request: Request, session: Session = Depends(get_session)):
    auth = google_health.get_auth(session)
    if auth is not None:
        google_health.revoke(auth.refresh_token)
        session.delete(auth)
        session.commit()
    return _redirect(request, "/google")


@router.post("/google/retry")
def google_retry(request: Request, background_tasks: BackgroundTasks, session: Session = Depends(get_session)):
    if google_health.get_status(session) == Status.connected:
        background_tasks.add_task(google_health.retry_all)
    return _redirect(request, "/google")


@router.post("/google/sync/{day}")
def google_sync_day(
    day: date_cls,
    request: Request,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    status = google_health.get_status(session)
    if status in (Status.off, Status.disconnected):
        raise HTTPException(400, "Connect Google Health first")
    ids = google_health.mark_day(session, day)
    session.commit()
    if status == Status.connected and ids:
        background_tasks.add_task(google_health.sync_entries, ids)
    return _redirect(request, f"/day/{day.isoformat()}")
