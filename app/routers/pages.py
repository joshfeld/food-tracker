from __future__ import annotations

from datetime import date as date_cls
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session, select

from app.db import get_session
from app.deps import templates, today_local
from app.models import Food, MealType, Recipe
from app.routers.targets import get_target_for
from app.routers.weight import weight_card_context
from app.services import google_health
from app.services.weight_plan import ensure_weekly_target
from app.services.nutrition import (
    day_totals,
    entries_for_day,
    group_by_meal,
    log_entry_macros,
    omitted_names,
)

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def home():
    today = today_local()
    return RedirectResponse(f"/day/{today.isoformat()}", status_code=303)


@router.get("/day/{day}", response_class=HTMLResponse)
def day_view(day: date_cls, request: Request, session: Session = Depends(get_session)):
    ensure_weekly_target(session, today_local())
    entries = entries_for_day(session, day)
    by_meal = group_by_meal(entries)
    totals = day_totals(entries)
    target = get_target_for(session, day)

    meals = []
    for meal_type in MealType:
        meal_entries = by_meal[meal_type]
        meal_total = day_totals(meal_entries)
        meals.append(
            {
                "type": meal_type,
                "label": meal_type.value.capitalize(),
                "entries": [
                    {
                        "id": e.id,
                        "name": e.food.name if e.food else (e.recipe.name if e.recipe else "(deleted)"),
                        "quantity": e.quantity,
                        "kind": e.kind.value,
                        "serving_label": (e.food.serving_label if e.food else None),
                        "macros": log_entry_macros(e).rounded(),
                        "omitted": omitted_names(e),
                        "google_sync": e.google_sync,
                        "google_error": e.google_error,
                    }
                    for e in meal_entries
                ],
                "totals": meal_total.rounded(),
            }
        )

    foods = list(session.exec(select(Food).order_by(Food.is_favorite.desc(), Food.name)))  # type: ignore[attr-defined]
    recipes = list(session.exec(select(Recipe).order_by(Recipe.is_favorite.desc(), Recipe.name)))  # type: ignore[attr-defined]

    target_view = None
    if target:
        target_view = {
            "kcal": target.kcal,
            "fat_g": target.fat_g,
            "carbs_g": target.carbs_g,
            "protein_g": target.protein_g,
            "sugar_g": target.sugar_g,
        }

    return templates.TemplateResponse(
        "pages/day.html",
        {
            "request": request,
            "day": day,
            "prev_day": day - timedelta(days=1),
            "next_day": day + timedelta(days=1),
            "today": today_local(),
            "google_status": google_health.get_status(session),
            "meals": meals,
            "totals": totals.rounded(),
            "target": target_view,
            "foods": foods,
            "recipes": recipes,
            "weight_card": weight_card_context(session, day),
        },
    )
