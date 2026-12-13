"""Per-meal/per-day nutrition math.

All `Food` rows store macros for one serving. A `RecipeIngredient` references a
food and how many servings of it the recipe contains. A `LogEntry.quantity` is
also in servings (of the food or recipe).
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


def food_macros_per_serving(food: Food) -> Macros:
    return Macros(
        kcal=food.kcal_per_serving,
        fat=food.fat_per_serving,
        carbs=food.carbs_per_serving,
        protein=food.protein_per_serving,
        sugar=food.sugar_per_serving,
    )


def food_macros_for_servings(food: Food, servings: float) -> Macros:
    return food_macros_per_serving(food) * servings


def recipe_total_macros(recipe: Recipe) -> Macros:
    """Total macros across the whole recipe (all servings combined)."""
    total = Macros()
    for ing in recipe.ingredients:
        if ing.food is None:
            continue
        total = total + food_macros_for_servings(ing.food, ing.servings)
    return total


def recipe_per_serving_macros(recipe: Recipe) -> Macros:
    servings = recipe.servings if recipe.servings and recipe.servings > 0 else 1.0
    return recipe_total_macros(recipe) * (1.0 / servings)


def _omitted_ingredients(entry: LogEntry) -> list[RecipeIngredient]:
    if entry.kind != LogKind.recipe or entry.recipe is None:
        return []
    return [
        o.ingredient
        for o in entry.omissions
        if o.ingredient is not None and o.ingredient.recipe_id == entry.recipe_id
    ]


def omitted_names(entry: LogEntry) -> list[str]:
    """Food names of the recipe ingredients this entry left out."""
    return [ing.food.name for ing in _omitted_ingredients(entry) if ing.food is not None]


def log_entry_macros(entry: LogEntry) -> Macros:
    """A log entry's quantity is always in servings (of food or recipe).

    A recipe serving with ingredients left out counts the recipe's total minus
    those ingredients, divided by the recipe's servings as usual.
    """
    if entry.kind == LogKind.food and entry.food is not None:
        return food_macros_for_servings(entry.food, entry.quantity)
    if entry.kind == LogKind.recipe and entry.recipe is not None:
        recipe = entry.recipe
        total = recipe_total_macros(recipe)
        for ing in _omitted_ingredients(entry):
            if ing.food is not None:
                total = total + food_macros_for_servings(ing.food, ing.servings) * -1.0
        servings = recipe.servings if recipe.servings and recipe.servings > 0 else 1.0
        return total * (entry.quantity / servings)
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


def _build_ingredient_view(ing: RecipeIngredient) -> dict:
    macros = food_macros_for_servings(ing.food, ing.servings) if ing.food else Macros()
    return {
        "id": ing.id,
        "food_id": ing.food_id,
        "food_name": ing.food.name if ing.food else "(deleted)",
        "servings": ing.servings,
        "serving_label": ing.food.serving_label if ing.food else None,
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
