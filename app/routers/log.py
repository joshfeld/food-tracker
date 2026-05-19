from __future__ import annotations

from datetime import date as date_cls

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from app.db import get_session
from app.deps import is_htmx, templates
from app.models import Food, LogEntry, LogKind, MealType, Recipe

router = APIRouter()


@router.post("/log")
def create_log(
    request: Request,
    date: date_cls = Form(...),
    meal_type: MealType = Form(...),
    kind: LogKind = Form(...),
    food_id: int | None = Form(None),
    recipe_id: int | None = Form(None),
    quantity: float = Form(...),
    session: Session = Depends(get_session),
):
    if quantity <= 0:
        raise HTTPException(400, "Quantity must be positive")
    if kind == LogKind.food:
        if not food_id or not session.get(Food, food_id):
            raise HTTPException(400, "Invalid food_id")
        recipe_id = None
    else:
        if not recipe_id or not session.get(Recipe, recipe_id):
            raise HTTPException(400, "Invalid recipe_id")
        food_id = None
    entry = LogEntry(
        date=date,
        meal_type=meal_type,
        kind=kind,
        food_id=food_id,
        recipe_id=recipe_id,
        quantity=quantity,
    )
    session.add(entry)
    session.commit()
    target = f"/day/{date.isoformat()}"
    if is_htmx(request):
        # Tell HTMX to redirect the whole page so the dashboard rerenders.
        response = HTMLResponse("")
        response.headers["HX-Redirect"] = target
        return response
    return RedirectResponse(target, status_code=303)


@router.post("/log/{entry_id}/delete")
def delete_log(
    entry_id: int,
    request: Request,
    session: Session = Depends(get_session),
):
    entry = session.get(LogEntry, entry_id)
    if not entry:
        raise HTTPException(404)
    day = entry.date
    session.delete(entry)
    session.commit()
    target = f"/day/{day.isoformat()}"
    if is_htmx(request):
        response = HTMLResponse("")
        response.headers["HX-Redirect"] = target
        return response
    return RedirectResponse(target, status_code=303)
