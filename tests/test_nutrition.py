from __future__ import annotations

from app.models import Food, Recipe, RecipeIngredient
from app.services.nutrition import (
    food_macros_for_servings,
    recipe_per_serving_macros,
    recipe_total_macros,
)


def make_food(**kw) -> Food:
    base = dict(
        name="X",
        kcal_per_serving=200,
        fat_per_serving=10,
        carbs_per_serving=20,
        protein_per_serving=15,
        sugar_per_serving=5,
    )
    base.update(kw)
    return Food(**base)


def test_food_macros_for_servings_scales_linearly():
    f = make_food(kcal_per_serving=200)
    m = food_macros_for_servings(f, 2.5)
    assert m.kcal == 500
    assert m.fat == 25
    assert m.carbs == 50
    assert m.protein == 37.5
    assert m.sugar == 12.5


def test_recipe_per_serving_divides_by_servings():
    # Two foods, each defined as one serving = 100g equivalent
    chicken = make_food(kcal_per_serving=165, protein_per_serving=31, fat_per_serving=3.6, carbs_per_serving=0, sugar_per_serving=0)
    rice = make_food(kcal_per_serving=130, protein_per_serving=2.7, fat_per_serving=0.3, carbs_per_serving=28, sugar_per_serving=0.1)
    chicken.id = 1
    rice.id = 2

    recipe = Recipe(name="Chicken & rice", servings=4)
    recipe.ingredients = [
        RecipeIngredient(food_id=1, food=chicken, servings=6),  # 6 * 165 = 990 kcal
        RecipeIngredient(food_id=2, food=rice, servings=4),     # 4 * 130 = 520 kcal
    ]

    total = recipe_total_macros(recipe)
    assert total.kcal == 990 + 520

    per = recipe_per_serving_macros(recipe)
    assert per.kcal == (990 + 520) / 4


def test_recipe_servings_zero_treated_as_one():
    f = make_food()
    f.id = 1
    recipe = Recipe(name="x", servings=0)
    recipe.ingredients = [RecipeIngredient(food_id=1, food=f, servings=1)]
    per = recipe_per_serving_macros(recipe)
    assert per.kcal == 200
