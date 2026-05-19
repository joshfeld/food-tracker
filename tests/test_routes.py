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
    for meal in ("Breakfast", "Lunch", "Dinner", "Snack"):
        assert meal in r.text


def test_create_and_log_food(client):
    # Create a custom food: 1 medium apple = 95 kcal
    r = client.post(
        "/foods",
        data={
            "name": "Medium apple",
            "serving_label": "1 apple",
            "serving_grams": 182,
            "kcal_per_serving": 95,
            "fat_per_serving": 0.3,
            "carbs_per_serving": 25,
            "protein_per_serving": 0.5,
            "sugar_per_serving": 19,
        },
        follow_redirects=False,
    )
    assert r.status_code == 303

    r = client.get("/foods")
    assert "Medium apple" in r.text

    foods = client.get("/api/foods").json()
    apple = next(f for f in foods if f["name"] == "Medium apple")
    assert apple["kcal_per_serving"] == 95
    assert apple["serving_label"] == "1 apple"

    # Log 2 servings for today's lunch — 190 kcal
    today = date.today()
    r = client.post(
        "/log",
        data={
            "date": today.isoformat(),
            "meal_type": "lunch",
            "item": f"f:{apple['id']}",
            "quantity": 2,
        },
        follow_redirects=False,
    )
    assert r.status_code == 303

    r = client.get(f"/day/{today.isoformat()}")
    assert "Medium apple" in r.text
    assert "190" in r.text  # 2 servings * 95 kcal
    assert "2 servings" in r.text


def test_log_rejects_invalid_item(client):
    today = date.today().isoformat()
    r = client.post(
        "/log",
        data={"date": today, "meal_type": "lunch", "item": "x:1", "quantity": 1},
    )
    assert r.status_code == 400


def test_favorite_toggle(client):
    client.post(
        "/foods",
        data={
            "name": "Fav food",
            "kcal_per_serving": 100,
            "fat_per_serving": 0,
            "carbs_per_serving": 0,
            "protein_per_serving": 0,
            "sugar_per_serving": 0,
        },
    )
    food = next(f for f in client.get("/api/foods").json() if f["name"] == "Fav food")
    assert food["is_favorite"] is False
    client.post(f"/foods/{food['id']}/favorite", headers={"HX-Request": "true"})
    food = next(f for f in client.get("/api/foods").json() if f["name"] == "Fav food")
    assert food["is_favorite"] is True


def test_recipe_per_serving_math(client):
    # Two foods, each defined as "1 serving = 100 g" worth
    client.post("/foods", data={"name": "Chicken", "kcal_per_serving": 165, "fat_per_serving": 3.6, "carbs_per_serving": 0, "protein_per_serving": 31, "sugar_per_serving": 0})
    client.post("/foods", data={"name": "Rice",    "kcal_per_serving": 130, "fat_per_serving": 0.3, "carbs_per_serving": 28, "protein_per_serving": 2.7, "sugar_per_serving": 0.1})
    foods = {f["name"]: f for f in client.get("/api/foods").json()}

    # /recipes/new is a GET that creates and redirects to /recipes/{id}/edit
    r = client.get("/recipes/new", follow_redirects=False)
    assert r.status_code == 303
    recipe_url = r.headers["location"]
    recipe_id = int(recipe_url.rstrip("/edit").rsplit("/", 1)[-1])

    client.post(
        f"/recipes/{recipe_id}",
        data={"name": "Chicken & rice", "servings": 4, "is_favorite": False},
    )

    # 6 servings of chicken + 4 servings of rice
    client.post(
        f"/recipes/{recipe_id}/ingredients",
        data={"food_id": foods["Chicken"]["id"], "servings": 6},
    )
    client.post(
        f"/recipes/{recipe_id}/ingredients",
        data={"food_id": foods["Rice"]["id"], "servings": 4},
    )

    page = client.get(f"/recipes/{recipe_id}/edit").text
    # Total kcal = 6*165 + 4*130 = 990 + 520 = 1510 ; per-serving = 377.5
    assert "1510" in page
    assert "377.5" in page

    # Log 1.5 servings of the recipe -> 1.5 * 377.5 = 566.25 kcal
    today = date.today()
    r = client.post(
        "/log",
        data={
            "date": today.isoformat(),
            "meal_type": "dinner",
            "item": f"r:{recipe_id}",
            "quantity": 1.5,
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    day_html = client.get(f"/day/{today.isoformat()}").text
    # & is HTML-escaped in rendered output
    assert "Chicken &amp; rice" in day_html
    assert "566" in day_html  # rounded display
