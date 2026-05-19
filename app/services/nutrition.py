"""Per-meal/per-day nutrition math.

All `Food` rows store macros per 100g. A serving = (food.serving_grams or 100).
Recipe per-serving macros are computed by summing ingredient grams * food per-gram
and dividing by recipe.servings.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date

from sqlmodel import Session, select

from app.models import Food, LogEntry, LogKind, MealType, Recipe, RecipeIngredient

MACRO_FIELDS = ("kcal", "fat", "carbs", "protein", "sugar")


@dataclass
class Macros:
    kcal: float = 0.0
    fat: float = 0.0
    carbs: float = 0.0
    protein: float = 0.0
    sugar: float = 0.0

    def __add__(self, other: "Macros") -> "Macros":
        return Macros(
            kcal=self.kcal + other.kcal,
            fat=self.fat + other.fat,
            carbs=self.carbs + other.carbs,
            protein=self.protein + other.protein,
            sugar=self.sugar + other.sugar,
        )

    def __mul__(self, scalar: float) -> "Macros":
        return Macros(
            kcal=self.kcal * scalar,
            fat=self.fat * scalar,
            carbs=self.carbs * scalar,
            protein=self.protein * scalar,
            sugar=self.sugar * scalar,
        )

    def rounded(self, ndigits: int = 1) -> dict[str, float]:
        return {k: round(v, ndigits) for k, v in asdict(self).items()}


def food_macros_per_gram(food: Food) -> Macros:
    return Macros(
        kcal=food.kcal_per_100g / 100.0,
        fat=food.fat_per_100g / 100.0,
        carbs=food.carbs_per_100g / 100.0,
        protein=food.protein_per_100g / 100.0,
        sugar=food.sugar_per_100g / 100.0,
    )


def food_macros_for_grams(food: Food, grams: float) -> Macros:
    return food_macros_per_gram(food) * grams


def recipe_total_macros(recipe: Recipe) -> Macros:
    """Total macros across the whole recipe (all servings combined)."""
    total = Macros()
    for ing in recipe.ingredients:
        if ing.food is None:
            continue
        total = total + food_macros_for_grams(ing.food, ing.grams)
    return total


def recipe_per_serving_macros(recipe: Recipe) -> Macros:
    servings = recipe.servings if recipe.servings and recipe.servings > 0 else 1.0
    return recipe_total_macros(recipe) * (1.0 / servings)


def log_entry_macros(entry: LogEntry) -> Macros:
    if entry.kind == LogKind.food and entry.food is not None:
        return food_macros_for_grams(entry.food, entry.quantity)
    if entry.kind == LogKind.recipe and entry.recipe is not None:
        return recipe_per_serving_macros(entry.recipe) * entry.quantity
    return Macros()


def entries_for_day(session: Session, day: date) -> list[LogEntry]:
    stmt = select(LogEntry).where(LogEntry.date == day).order_by(LogEntry.created_at)
    return list(session.exec(stmt))


def day_totals(entries: list[LogEntry]) -> Macros:
    total = Macros()
    for e in entries:
        total = total + log_entry_macros(e)
    return total


def group_by_meal(entries: list[LogEntry]) -> dict[MealType, list[LogEntry]]:
    out: dict[MealType, list[LogEntry]] = {m: [] for m in MealType}
    for e in entries:
        out[e.meal_type].append(e)
    return out


def display_name(entry: LogEntry) -> str:
    if entry.kind == LogKind.food and entry.food is not None:
        return entry.food.name
    if entry.kind == LogKind.recipe and entry.recipe is not None:
        return entry.recipe.name
    return "(deleted)"


def quantity_label(entry: LogEntry) -> str:
    if entry.kind == LogKind.food:
        return f"{entry.quantity:g} g"
    return f"{entry.quantity:g} serving" + ("s" if entry.quantity != 1 else "")


def ingredient_lookup(session: Session, food_ids: list[int]) -> dict[int, Food]:
    if not food_ids:
        return {}
    foods = session.exec(select(Food).where(Food.id.in_(food_ids))).all()  # type: ignore[arg-type]
    return {f.id: f for f in foods if f.id is not None}


def _build_ingredient_view(ing: RecipeIngredient) -> dict:
    macros = food_macros_for_grams(ing.food, ing.grams) if ing.food else Macros()
    return {
        "id": ing.id,
        "food_id": ing.food_id,
        "food_name": ing.food.name if ing.food else "(deleted)",
        "grams": ing.grams,
        "macros": macros.rounded(),
    }


def recipe_view(recipe: Recipe) -> dict:
    """Render-friendly summary for templates."""
    total = recipe_total_macros(recipe)
    per_serving = total * (1.0 / (recipe.servings or 1.0))
    return {
        "id": recipe.id,
        "name": recipe.name,
        "servings": recipe.servings,
        "notes": recipe.notes,
        "is_favorite": recipe.is_favorite,
        "ingredients": [_build_ingredient_view(i) for i in recipe.ingredients],
        "total": total.rounded(),
        "per_serving": per_serving.rounded(),
    }
