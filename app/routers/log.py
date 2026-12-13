from __future__ import annotations

from datetime import date as date_cls

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from app.db import get_session
from app.deps import is_htmx
from app.models import Food, LogEntry, LogEntryOmission, LogKind, MealType, Recipe
from app.services import google_health

router = APIRouter()


def _parse_item(item: str) -> tuple[LogKind, int]:
    """Parse the combined picker value: 'f:123' or 'r:456'."""
    try:
        kind_code, raw_id = item.split(":", 1)
        target_id = int(raw_id)
    except (ValueError, AttributeError):
        raise HTTPException(400, "Invalid item")
    if kind_code == "f":
        return LogKind.food, target_id
    if kind_code == "r":
        return LogKind.recipe, target_id
    raise HTTPException(400, "Invalid item kind")


@router.post("/log")
def create_log(
    request: Request,
    background_tasks: BackgroundTasks,
    date: date_cls = Form(...),
    meal_type: MealType = Form(...),
    item: str = Form(...),
    quantity: float = Form(...),
    omit: list[int] = Form([]),
    session: Session = Depends(get_session),
):
    if quantity <= 0:
        raise HTTPException(400, "Servings must be positive")
    kind, target_id = _parse_item(item)
    omit_ids: set[int] = set()
    food_id: int | None = None
    recipe_id: int | None = None
    if kind == LogKind.food:
        if not session.get(Food, target_id):
            raise HTTPException(400, "Unknown food")
        food_id = target_id
    else:
        recipe = session.get(Recipe, target_id)
        if not recipe:
            raise HTTPException(400, "Unknown recipe")
        recipe_id = target_id
        omit_ids = set(omit)
        if not omit_ids <= {ing.id for ing in recipe.ingredients}:
            raise HTTPException(400, "Can only leave out this recipe's ingredients")
    entry = LogEntry(
        date=date,
        meal_type=meal_type,
        kind=kind,
        food_id=food_id,
        recipe_id=recipe_id,
        quantity=quantity,
        omissions=[LogEntryOmission(recipe_ingredient_id=i) for i in sorted(omit_ids)],
    )
    session.add(entry)
    sync_now = google_health.mark_for_sync(session, entry)
    session.commit()
    if sync_now:
        background_tasks.add_task(google_health.sync_entry, entry.id)
    target = f"/day/{date.isoformat()}"
    if is_htmx(request):
        response = HTMLResponse("")
        response.headers["HX-Redirect"] = target
        return response
    return RedirectResponse(target, status_code=303)


@router.post("/log/{entry_id}")
def update_log(
    entry_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    quantity: float = Form(...),
    session: Session = Depends(get_session),
):
    entry = session.get(LogEntry, entry_id)
    if not entry:
        raise HTTPException(404)
    if quantity <= 0:
        raise HTTPException(400, "Servings must be positive")
    entry.quantity = quantity
    session.add(entry)
    sync_now = google_health.mark_for_sync(session, entry)
    session.commit()
    if sync_now:
        background_tasks.add_task(google_health.sync_entry, entry.id)
    target = f"/day/{entry.date.isoformat()}"
    if is_htmx(request):
        response = HTMLResponse("")
        response.headers["HX-Redirect"] = target
        return response
    return RedirectResponse(target, status_code=303)


@router.post("/log/{entry_id}/delete")
def delete_log(
    entry_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    entry = session.get(LogEntry, entry_id)
    if not entry:
        raise HTTPException(404)
    day = entry.date
    remote_name = google_health.forget_entry(session, entry)
    session.delete(entry)
    session.commit()
    if remote_name:
        background_tasks.add_task(google_health.delete_remote, remote_name)
    target = f"/day/{day.isoformat()}"
    if is_htmx(request):
        response = HTMLResponse("")
        response.headers["HX-Redirect"] = target
        return response
    return RedirectResponse(target, status_code=303)
