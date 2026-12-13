from __future__ import annotations

from datetime import date as date_cls

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session, or_, select

from app.db import get_session
from app.deps import is_htmx, templates, today_local
from app.models import Food, FoodSource, LogEntry, LogKind, MealType
from app.services import google_health
from app.services.usda import UsdaClient

router = APIRouter()


def _search_foods(session: Session, q: str | None, favorites_only: bool) -> list[Food]:
    stmt = select(Food)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(or_(Food.name.ilike(like), Food.brand.ilike(like)))  # type: ignore[attr-defined]
    if favorites_only:
        stmt = stmt.where(Food.is_favorite == True)  # noqa: E712
    stmt = stmt.order_by(Food.is_favorite.desc(), Food.name)  # type: ignore[attr-defined]
    return list(session.exec(stmt))


# ---- HTML routes ----


@router.get("/foods", response_class=HTMLResponse)
def list_foods(
    request: Request,
    q: str | None = None,
    favorites: int = 0,
    session: Session = Depends(get_session),
):
    foods = _search_foods(session, q, bool(favorites))
    ctx = {"request": request, "foods": foods, "q": q or "", "favorites_only": bool(favorites)}
    if is_htmx(request):
        return templates.TemplateResponse("partials/food_rows.html", ctx)
    return templates.TemplateResponse("pages/foods.html", ctx)


@router.get("/foods/new", response_class=HTMLResponse)
def new_food_form(request: Request):
    return templates.TemplateResponse(
        "pages/food_form.html", {"request": request, "food": None}
    )


@router.get("/foods/{food_id}/edit", response_class=HTMLResponse)
def edit_food_form(food_id: int, request: Request, session: Session = Depends(get_session)):
    food = session.get(Food, food_id)
    if not food:
        raise HTTPException(404)
    return templates.TemplateResponse(
        "pages/food_form.html", {"request": request, "food": food}
    )


@router.post("/foods")
def create_food(
    name: str = Form(...),
    brand: str | None = Form(None),
    kcal_per_serving: float = Form(0.0),
    fat_per_serving: float = Form(0.0),
    carbs_per_serving: float = Form(0.0),
    protein_per_serving: float = Form(0.0),
    sugar_per_serving: float = Form(0.0),
    serving_grams: float | None = Form(None),
    serving_label: str | None = Form(None),
    is_favorite: bool = Form(False),
    session: Session = Depends(get_session),
):
    food = Food(
        name=name.strip(),
        brand=(brand or "").strip() or None,
        source=FoodSource.custom,
        kcal_per_serving=max(0.0, kcal_per_serving),
        fat_per_serving=max(0.0, fat_per_serving),
        carbs_per_serving=max(0.0, carbs_per_serving),
        protein_per_serving=max(0.0, protein_per_serving),
        sugar_per_serving=max(0.0, sugar_per_serving),
        serving_grams=serving_grams if serving_grams and serving_grams > 0 else None,
        serving_label=(serving_label or "").strip() or None,
        is_favorite=is_favorite,
    )
    session.add(food)
    session.commit()
    return RedirectResponse("/foods", status_code=303)


@router.post("/foods/{food_id}")
def update_food(
    food_id: int,
    name: str = Form(...),
    brand: str | None = Form(None),
    kcal_per_serving: float = Form(0.0),
    fat_per_serving: float = Form(0.0),
    carbs_per_serving: float = Form(0.0),
    protein_per_serving: float = Form(0.0),
    sugar_per_serving: float = Form(0.0),
    serving_grams: float | None = Form(None),
    serving_label: str | None = Form(None),
    is_favorite: bool = Form(False),
    session: Session = Depends(get_session),
):
    food = session.get(Food, food_id)
    if not food:
        raise HTTPException(404)
    food.name = name.strip()
    food.brand = (brand or "").strip() or None
    food.kcal_per_serving = max(0.0, kcal_per_serving)
    food.fat_per_serving = max(0.0, fat_per_serving)
    food.carbs_per_serving = max(0.0, carbs_per_serving)
    food.protein_per_serving = max(0.0, protein_per_serving)
    food.sugar_per_serving = max(0.0, sugar_per_serving)
    food.serving_grams = serving_grams if serving_grams and serving_grams > 0 else None
    food.serving_label = (serving_label or "").strip() or None
    food.is_favorite = is_favorite
    session.add(food)
    session.commit()
    return RedirectResponse("/foods", status_code=303)


@router.post("/foods/{food_id}/delete")
def delete_food(food_id: int, session: Session = Depends(get_session)):
    food = session.get(Food, food_id)
    if food:
        session.delete(food)
        session.commit()
    return RedirectResponse("/foods", status_code=303)


@router.post("/foods/{food_id}/favorite", response_class=HTMLResponse)
def toggle_favorite(food_id: int, request: Request, session: Session = Depends(get_session)):
    food = session.get(Food, food_id)
    if not food:
        raise HTTPException(404)
    food.is_favorite = not food.is_favorite
    session.add(food)
    session.commit()
    if is_htmx(request):
        return templates.TemplateResponse(
            "partials/favorite_button.html",
            {"request": request, "f": food},
        )
    return RedirectResponse("/foods", status_code=303)


# ---- USDA search/import ----


@router.get("/foods/search-usda", response_class=HTMLResponse)
async def search_usda(request: Request, q: str = Query("")):
    if not q.strip():
        return templates.TemplateResponse(
            "partials/usda_results.html",
            {"request": request, "results": [], "error": None, "q": q},
        )
    client = UsdaClient()
    try:
        results = await client.search(q, page_size=20)
        error = None
    except httpx.TimeoutException:
        results = []
        error = "USDA FoodData Central isn’t responding right now. Please try again in a bit."
    except httpx.HTTPStatusError as exc:
        results = []
        if exc.response.status_code == 429:
            error = "Too many requests to USDA FoodData Central. Please wait a moment and try again."
        elif exc.response.status_code in (401, 403):
            error = "USDA FoodData Central rejected the request — check the API key configuration."
        else:
            error = "USDA FoodData Central returned an error. Please try again later."
    except httpx.RequestError:
        results = []
        error = "Couldn’t reach USDA FoodData Central. Check your connection and try again."
    except Exception:
        results = []
        error = "Something went wrong searching USDA FoodData Central. Please try again."
    finally:
        await client.aclose()
    return templates.TemplateResponse(
        "partials/usda_results.html",
        {"request": request, "results": results, "error": error, "q": q},
    )


@router.post("/foods/import-usda/{fdc_id}")
async def import_usda(fdc_id: int, request: Request, session: Session = Depends(get_session)):
    existing = session.exec(select(Food).where(Food.fdc_id == fdc_id)).first()
    if existing is None:
        client = UsdaClient()
        try:
            data = await client.get(fdc_id)
        finally:
            await client.aclose()
        if not data.has_energy:
            raise HTTPException(422, "USDA has no calorie data for this food")
        existing = Food(
            name=data.name,
            brand=data.brand,
            source=FoodSource.usda,
            fdc_id=data.fdc_id,
            kcal_per_serving=data.kcal_per_serving,
            fat_per_serving=data.fat_per_serving,
            carbs_per_serving=data.carbs_per_serving,
            protein_per_serving=data.protein_per_serving,
            sugar_per_serving=data.sugar_per_serving,
            serving_grams=data.serving_grams,
            serving_label=data.serving_label,
        )
        session.add(existing)
        session.commit()
        session.refresh(existing)
    if is_htmx(request):
        response = templates.TemplateResponse(
            "partials/usda_imported.html",
            {"request": request, "food": existing},
        )
        # The Foods page's list listens for this and reloads itself.
        response.headers["HX-Trigger"] = "foods-changed"
        return response
    return RedirectResponse("/foods", status_code=303)


# ---- Quick-log from the Foods page ----


def _get_food_or_404(session: Session, food_id: int) -> Food:
    food = session.get(Food, food_id)
    if not food:
        raise HTTPException(404)
    return food


@router.get("/foods/{food_id}/log-button", response_class=HTMLResponse)
def food_log_button(food_id: int, request: Request, session: Session = Depends(get_session)):
    food = _get_food_or_404(session, food_id)
    return templates.TemplateResponse(
        "partials/food_log_button.html", {"request": request, "f": food}
    )


@router.get("/foods/{food_id}/log-form", response_class=HTMLResponse)
def food_log_form(food_id: int, request: Request, session: Session = Depends(get_session)):
    food = _get_food_or_404(session, food_id)
    return templates.TemplateResponse(
        "partials/food_log_form.html",
        {"request": request, "f": food, "today": today_local()},
    )


@router.post("/foods/{food_id}/log", response_class=HTMLResponse)
def food_log_create(
    food_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    date: date_cls = Form(...),
    meal_type: MealType = Form(...),
    quantity: float = Form(...),
    session: Session = Depends(get_session),
):
    food = _get_food_or_404(session, food_id)
    if quantity <= 0:
        raise HTTPException(400, "Servings must be positive")
    entry = LogEntry(
        date=date,
        meal_type=meal_type,
        kind=LogKind.food,
        food_id=food.id,
        quantity=quantity,
    )
    session.add(entry)
    sync_now = google_health.mark_for_sync(session, entry)
    session.commit()
    session.refresh(entry)
    if sync_now:
        background_tasks.add_task(google_health.sync_entry, entry.id)
    return templates.TemplateResponse(
        "partials/food_log_added.html",
        {"request": request, "f": food, "entry": entry, "meal_type": meal_type},
    )


# ---- JSON helpers (used by HTMX pickers) ----


@router.get("/api/foods")
def api_list_foods(
    q: str | None = None,
    favorites: int = 0,
    session: Session = Depends(get_session),
):
    foods = _search_foods(session, q, bool(favorites))
    return [
        {
            "id": f.id,
            "name": f.name,
            "brand": f.brand,
            "kcal_per_serving": f.kcal_per_serving,
            "serving_grams": f.serving_grams,
            "serving_label": f.serving_label,
            "is_favorite": f.is_favorite,
        }
        for f in foods
    ]
