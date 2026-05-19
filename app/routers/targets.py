from __future__ import annotations

from datetime import date as date_cls

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session, select

from app.db import get_session
from app.deps import templates, today_local
from app.models import DailyTarget

router = APIRouter()


def get_target_for(session: Session, day: date_cls) -> DailyTarget | None:
    stmt = (
        select(DailyTarget)
        .where(DailyTarget.effective_from <= day)
        .order_by(DailyTarget.effective_from.desc())  # type: ignore[attr-defined]
        .limit(1)
    )
    return session.exec(stmt).first()


@router.get("/targets", response_class=HTMLResponse)
def show_targets(request: Request, session: Session = Depends(get_session)):
    history = list(
        session.exec(select(DailyTarget).order_by(DailyTarget.effective_from.desc()))  # type: ignore[attr-defined]
    )
    current = history[0] if history else None
    return templates.TemplateResponse(
        "pages/targets.html",
        {"request": request, "history": history, "current": current, "today": today_local()},
    )


@router.post("/targets")
def set_target(
    effective_from: date_cls = Form(...),
    kcal: float = Form(...),
    fat_g: float = Form(...),
    carbs_g: float = Form(...),
    protein_g: float = Form(...),
    sugar_g: float = Form(...),
    session: Session = Depends(get_session),
):
    existing = session.exec(
        select(DailyTarget).where(DailyTarget.effective_from == effective_from)
    ).first()
    if existing:
        existing.kcal = kcal
        existing.fat_g = fat_g
        existing.carbs_g = carbs_g
        existing.protein_g = protein_g
        existing.sugar_g = sugar_g
        session.add(existing)
    else:
        session.add(
            DailyTarget(
                effective_from=effective_from,
                kcal=kcal,
                fat_g=fat_g,
                carbs_g=carbs_g,
                protein_g=protein_g,
                sugar_g=sugar_g,
            )
        )
    session.commit()
    return RedirectResponse("/targets", status_code=303)
