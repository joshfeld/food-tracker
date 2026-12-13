from __future__ import annotations

from datetime import date as date_cls
from datetime import timedelta

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from app.db import get_session
from app.deps import is_htmx, templates
from app.models import WeightEntry
from app.services import weight_plan as wp

router = APIRouter()


def _unit(session: Session) -> str:
    plan = wp.get_plan(session)
    return plan.unit if plan else "lb"


def weight_card_context(session: Session, day: date_cls) -> dict:
    """What the Day page's weight card shows for `day`."""
    unit = _unit(session)
    weights = wp.load_weights(session)
    trend = wp.trend_series(weights, day)
    week_ago = trend.get(day - timedelta(days=7))
    return {
        "day": day,
        "unit": unit,
        "weight": round(wp.from_kg(weights[day], unit), 1) if day in weights else None,
        "trend": wp.from_kg(trend[day], unit) if day in trend else None,
        "week_change": wp.from_kg(trend[day] - week_ago, unit) if day in trend and week_ago is not None else None,
        "has_plan": wp.get_active_plan(session) is not None,
    }


def _safe_next(next_url: str, fallback: str) -> str:
    return next_url if next_url.startswith("/") and not next_url.startswith("//") else fallback


@router.post("/weight", response_class=HTMLResponse)
def log_weight(
    request: Request,
    date: date_cls = Form(...),
    weight: float = Form(...),
    next: str = Form(""),
    session: Session = Depends(get_session),
):
    unit = _unit(session)
    kg = wp.to_kg(weight, unit)
    error = None if 30 <= kg <= 350 else f"That doesn't look like a weight in {unit}."
    if error is None:
        wp.upsert_weight(session, date, kg)
    if is_htmx(request):
        ctx = {"request": request, "wc": weight_card_context(session, date), "error": error}
        return templates.TemplateResponse("partials/weight_card.html", ctx)
    return RedirectResponse(_safe_next(next, f"/day/{date.isoformat()}"), status_code=303)


@router.post("/weight/{entry_id}/delete")
def delete_weight(entry_id: int, next: str = Form(""), session: Session = Depends(get_session)):
    entry = session.get(WeightEntry, entry_id)
    if entry:
        session.delete(entry)
        session.commit()
    return RedirectResponse(_safe_next(next, "/targets"), status_code=303)
