from __future__ import annotations

from datetime import date


def test_home_redirects_to_today(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (303, 307)
    assert "/day/" in r.headers["location"]


def test_day_view_empty(client):
    today = date.today().isoformat()
    r = client.get(f"/day/{today}")
    assert r.status_code == 200
    # Each meal type appears
    for meal in ("Breakfast", "Lunch", "Dinner", "Snack"):
        assert meal in r.text


def test_create_and_log_food(client):
    # Create a custom food
    r = client.post(
        "/foods",
        data={
            "name": "Test apple",
            "kcal_per_100g": 52,
            "fat_per_100g": 0.2,
            "carbs_per_100g": 14,
            "protein_per_100g": 0.3,
            "sugar_per_100g": 10,
        },
        follow_redirects=False,
    )
    assert r.status_code == 303

    # It appears in the list
    r = client.get("/foods")
    assert "Test apple" in r.text

    # Get its ID from the JSON endpoint
    foods = client.get("/api/foods").json()
    apple = next(f for f in foods if f["name"] == "Test apple")

    # Log 150 g for today's lunch
    today = date.today()
    r = client.post(
        "/log",
        data={
            "date": today.isoformat(),
            "meal_type": "lunch",
            "kind": "food",
            "food_id": apple["id"],
            "quantity": 150,
        },
        follow_redirects=False,
    )
    assert r.status_code == 303

    # Day view shows it (150g of 52kcal/100g = 78 kcal)
    r = client.get(f"/day/{today.isoformat()}")
    assert "Test apple" in r.text
    assert "78" in r.text  # the kcal cell


def test_favorite_toggle(client):
    client.post(
        "/foods",
        data={
            "name": "Fav food",
            "kcal_per_100g": 100,
            "fat_per_100g": 0,
            "carbs_per_100g": 0,
            "protein_per_100g": 0,
            "sugar_per_100g": 0,
        },
    )
    food = next(f for f in client.get("/api/foods").json() if f["name"] == "Fav food")
    assert food["is_favorite"] is False
    client.post(f"/foods/{food['id']}/favorite", headers={"HX-Request": "true"})
    food = next(f for f in client.get("/api/foods").json() if f["name"] == "Fav food")
    assert food["is_favorite"] is True


def test_recipe_per_serving_math(client):
    # Two ingredients
    client.post("/foods", data={"name": "Chicken", "kcal_per_100g": 165, "fat_per_100g": 3.6, "carbs_per_100g": 0, "protein_per_100g": 31, "sugar_per_100g": 0})
    client.post("/foods", data={"name": "Rice",    "kcal_per_100g": 130, "fat_per_100g": 0.3, "carbs_per_100g": 28, "protein_per_100g": 2.7, "sugar_per_100g": 0.1})
    foods = {f["name"]: f for f in client.get("/api/foods").json()}

    # Create empty recipe (POST to /recipes/new redirects to edit page)
    r = client.post("/recipes/new", follow_redirects=False)
    # /recipes/new is actually a GET that creates+redirects; do that instead.
    r = client.get("/recipes/new", follow_redirects=False)
    assert r.status_code == 303
    recipe_url = r.headers["location"]
    recipe_id = int(recipe_url.rstrip("/edit").rsplit("/", 1)[-1])

    # Update name + servings
    client.post(
        f"/recipes/{recipe_id}",
        data={"name": "Chicken & rice", "servings": 4, "is_favorite": False},
    )

    # Add ingredients
    client.post(
        f"/recipes/{recipe_id}/ingredients",
        data={"food_id": foods["Chicken"]["id"], "grams": 600},
    )
    client.post(
        f"/recipes/{recipe_id}/ingredients",
        data={"food_id": foods["Rice"]["id"], "grams": 400},
    )

    page = client.get(f"/recipes/{recipe_id}/edit").text
    # Total kcal = 6*165 + 4*130 = 990 + 520 = 1510 ; per-serving = 377.5
    assert "1510" in page
    assert "377.5" in page
