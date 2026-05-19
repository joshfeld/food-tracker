from __future__ import annotations

from app.models import Food, Recipe, RecipeIngredient
from app.services.nutrition import (
    food_macros_for_grams,
    recipe_per_serving_macros,
    recipe_total_macros,
)


def make_food(**kw) -> Food:
    base = dict(
        name="X",
        kcal_per_100g=200,
        fat_per_100g=10,
        carbs_per_100g=20,
        protein_per_100g=15,
        sugar_per_100g=5,
    )
    base.update(kw)
    return Food(**base)


def test_food_macros_for_grams_scales_linearly():
    f = make_food(kcal_per_100g=200)
    m = food_macros_for_grams(f, 250)  # 2.5x
    assert m.kcal == 500
    assert m.fat == 25
    assert m.carbs == 50
    assert m.protein == 37.5
    assert m.sugar == 12.5


def test_recipe_per_serving_divides_by_servings():
    chicken = make_food(kcal_per_100g=165, protein_per_100g=31, fat_per_100g=3.6, carbs_per_100g=0, sugar_per_100g=0)
    rice = make_food(kcal_per_100g=130, protein_per_100g=2.7, fat_per_100g=0.3, carbs_per_100g=28, sugar_per_100g=0.1)
    chicken.id = 1
    rice.id = 2

    recipe = Recipe(name="Chicken & rice", servings=4)
    recipe.ingredients = [
        RecipeIngredient(food_id=1, food=chicken, grams=600),  # 6 * 165 = 990 kcal
        RecipeIngredient(food_id=2, food=rice, grams=400),     # 4 * 130 = 520 kcal
    ]

    total = recipe_total_macros(recipe)
    assert total.kcal == 990 + 520

    per = recipe_per_serving_macros(recipe)
    assert per.kcal == (990 + 520) / 4


def test_recipe_servings_zero_treated_as_one():
    f = make_food()
    f.id = 1
    recipe = Recipe(name="x", servings=0)
    recipe.ingredients = [RecipeIngredient(food_id=1, food=f, grams=100)]
    per = recipe_per_serving_macros(recipe)
    assert per.kcal == 200
