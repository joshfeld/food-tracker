from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session, select

from app.db import get_session
from app.deps import is_htmx, templates
from app.models import Food, Recipe, RecipeIngredient
from app.services.nutrition import recipe_view

router = APIRouter()


def _get_recipe_or_404(session: Session, recipe_id: int) -> Recipe:
    recipe = session.get(Recipe, recipe_id)
    if not recipe:
        raise HTTPException(404)
    return recipe


@router.get("/recipes", response_class=HTMLResponse)
def list_recipes(request: Request, session: Session = Depends(get_session)):
    recipes = list(
        session.exec(select(Recipe).order_by(Recipe.is_favorite.desc(), Recipe.name))  # type: ignore[attr-defined]
    )
    views = [recipe_view(r) for r in recipes]
    return templates.TemplateResponse(
        "pages/recipes.html",
        {"request": request, "recipes": views},
    )


@router.get("/recipes/new", response_class=HTMLResponse)
def new_recipe(request: Request, session: Session = Depends(get_session)):
    recipe = Recipe(name="New recipe", servings=1.0)
    session.add(recipe)
    session.commit()
    session.refresh(recipe)
    return RedirectResponse(f"/recipes/{recipe.id}/edit", status_code=303)


@router.get("/recipes/{recipe_id}/edit", response_class=HTMLResponse)
def edit_recipe(recipe_id: int, request: Request, session: Session = Depends(get_session)):
    recipe = _get_recipe_or_404(session, recipe_id)
    foods = list(session.exec(select(Food).order_by(Food.is_favorite.desc(), Food.name)))  # type: ignore[attr-defined]
    return templates.TemplateResponse(
        "pages/recipe_edit.html",
        {"request": request, "recipe": recipe_view(recipe), "foods": foods},
    )


@router.get("/recipes/{recipe_id}/omit-fields", response_class=HTMLResponse)
def omit_fields(recipe_id: int, request: Request, session: Session = Depends(get_session)):
    """Checkboxes for leaving ingredients out when logging this recipe."""
    recipe = _get_recipe_or_404(session, recipe_id)
    return templates.TemplateResponse(
        "partials/recipe_omit_fields.html",
        {"request": request, "recipe": recipe_view(recipe)},
    )


@router.post("/recipes/{recipe_id}")
def update_recipe(
    recipe_id: int,
    name: str = Form(...),
    servings: float = Form(1.0),
    notes: str | None = Form(None),
    is_favorite: bool = Form(False),
    session: Session = Depends(get_session),
):
    recipe = _get_recipe_or_404(session, recipe_id)
    recipe.name = name.strip()
    recipe.servings = servings if servings > 0 else 1.0
    recipe.notes = (notes or "").strip() or None
    recipe.is_favorite = is_favorite
    session.add(recipe)
    session.commit()
    return RedirectResponse(f"/recipes/{recipe_id}/edit", status_code=303)


@router.post("/recipes/{recipe_id}/delete")
def delete_recipe(recipe_id: int, session: Session = Depends(get_session)):
    recipe = session.get(Recipe, recipe_id)
    if recipe:
        session.delete(recipe)
        session.commit()
    return RedirectResponse("/recipes", status_code=303)


@router.post("/recipes/{recipe_id}/ingredients", response_class=HTMLResponse)
def add_ingredient(
    recipe_id: int,
    request: Request,
    food_id: int = Form(...),
    servings: float = Form(...),
    session: Session = Depends(get_session),
):
    recipe = _get_recipe_or_404(session, recipe_id)
    food = session.get(Food, food_id)
    if not food or servings <= 0:
        raise HTTPException(400, "Invalid food or servings")
    ing = RecipeIngredient(recipe_id=recipe.id, food_id=food.id, servings=servings)
    session.add(ing)
    session.commit()
    session.refresh(recipe)
    if is_htmx(request):
        return templates.TemplateResponse(
            "partials/recipe_body.html",
            {"request": request, "recipe": recipe_view(recipe)},
        )
    return RedirectResponse(f"/recipes/{recipe_id}/edit", status_code=303)


@router.post("/recipes/{recipe_id}/ingredients/{ing_id}/delete", response_class=HTMLResponse)
def delete_ingredient(
    recipe_id: int,
    ing_id: int,
    request: Request,
    session: Session = Depends(get_session),
):
    ing = session.get(RecipeIngredient, ing_id)
    if ing and ing.recipe_id == recipe_id:
        session.delete(ing)
        session.commit()
    recipe = _get_recipe_or_404(session, recipe_id)
    if is_htmx(request):
        return templates.TemplateResponse(
            "partials/recipe_body.html",
            {"request": request, "recipe": recipe_view(recipe)},
        )
    return RedirectResponse(f"/recipes/{recipe_id}/edit", status_code=303)


@router.post("/recipes/{recipe_id}/favorite", response_class=HTMLResponse)
def toggle_favorite(recipe_id: int, request: Request, session: Session = Depends(get_session)):
    recipe = _get_recipe_or_404(session, recipe_id)
    recipe.is_favorite = not recipe.is_favorite
    session.add(recipe)
    session.commit()
    if is_htmx(request):
        return templates.TemplateResponse(
            "partials/recipe_favorite_button.html",
            {"request": request, "recipe": recipe},
        )
    return RedirectResponse("/recipes", status_code=303)
