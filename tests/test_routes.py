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
    assert 'value="2"' in r.text  # inline edit input prefilled to the logged quantity
    assert "servings" in r.text


def test_quick_log_from_foods_page(client):
    client.post(
        "/foods",
        data={
            "name": "Banana",
            "kcal_per_serving": 105,
            "fat_per_serving": 0.4,
            "carbs_per_serving": 27,
            "protein_per_serving": 1.3,
            "sugar_per_serving": 14,
        },
    )
    food = next(f for f in client.get("/api/foods").json() if f["name"] == "Banana")
    today = date.today()

    # The foods page has a quick-log button in each row
    foods_page = client.get("/foods").text
    assert f"/foods/{food['id']}/log-form" in foods_page

    # Fetch the inline form partial
    form = client.get(f"/foods/{food['id']}/log-form").text
    assert "Breakfast" in form
    assert f"/foods/{food['id']}/log" in form

    # Submit the form → returns the "added" confirmation partial
    r = client.post(
        f"/foods/{food['id']}/log",
        data={"date": today.isoformat(), "meal_type": "breakfast", "quantity": 2},
    )
    assert r.status_code == 200
    assert "Added to Breakfast" in r.text
    assert f"/foods/{food['id']}/log-form" in r.text  # "+ Log another" reopens

    # The day view shows the new entry (2 servings * 105 = 210 kcal)
    day_html = client.get(f"/day/{today.isoformat()}").text
    assert "Banana" in day_html
    assert "210" in day_html


def test_edit_log_quantity(client):
    client.post(
        "/foods",
        data={
            "name": "Snack bar",
            "kcal_per_serving": 100,
            "fat_per_serving": 0,
            "carbs_per_serving": 0,
            "protein_per_serving": 0,
            "sugar_per_serving": 0,
        },
    )
    food = next(f for f in client.get("/api/foods").json() if f["name"] == "Snack bar")

    today = date.today()
    client.post(
        "/log",
        data={
            "date": today.isoformat(),
            "meal_type": "breakfast",
            "item": f"f:{food['id']}",
            "quantity": 1,
        },
    )
    # Find the entry id from the day view's inline edit form action
    page = client.get(f"/day/{today.isoformat()}").text
    import re
    match = re.search(r'action="/log/(\d+)"', page)
    assert match, "Inline edit form not rendered"
    entry_id = int(match.group(1))

    # Bump to 2.5 servings
    r = client.post(f"/log/{entry_id}", data={"quantity": 2.5}, follow_redirects=False)
    assert r.status_code == 303
    page = client.get(f"/day/{today.isoformat()}").text
    assert "250" in page  # 2.5 * 100 kcal
    # Form shows the new value
    assert 'value="2.5"' in page


def test_edit_log_rejects_zero(client):
    client.post(
        "/foods",
        data={"name": "X", "kcal_per_serving": 1, "fat_per_serving": 0, "carbs_per_serving": 0, "protein_per_serving": 0, "sugar_per_serving": 0},
    )
    food = client.get("/api/foods").json()[0]
    today = date.today()
    client.post(
        "/log",
        data={"date": today.isoformat(), "meal_type": "lunch", "item": f"f:{food['id']}", "quantity": 1},
    )
    import re
    page = client.get(f"/day/{today.isoformat()}").text
    entry_id = int(re.search(r'action="/log/(\d+)"', page).group(1))
    r = client.post(f"/log/{entry_id}", data={"quantity": 0})
    assert r.status_code == 400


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


def test_usda_food_without_calorie_data_cannot_be_imported(client, monkeypatch):
    import json
    from pathlib import Path

    from app.services import usda

    oil = usda._normalize_detail(
        json.loads((Path(__file__).parent / "fixtures" / "usda" / "detail_foundation_olive_oil.json").read_text())
    )

    async def fake_search(self, query, page_size=25):
        return [oil]

    async def fake_get(self, fdc_id):
        return oil

    monkeypatch.setattr(usda.UsdaClient, "search", fake_search)
    monkeypatch.setattr(usda.UsdaClient, "get", fake_get)

    # Search results show the entry but offer no import button for it
    html = client.get("/foods/search-usda", params={"q": "olive oil"}).text
    assert "Oil, olive, extra virgin" in html
    assert "No calorie data" in html
    assert f"/foods/import-usda/{oil.fdc_id}" not in html

    # Posting the import directly is refused instead of saving a 0 kcal food
    r = client.post(f"/foods/import-usda/{oil.fdc_id}", follow_redirects=False)
    assert r.status_code == 422
    assert client.get("/api/foods").json() == []


def test_usda_import_tells_foods_list_to_refresh(client, monkeypatch):
    import json
    from pathlib import Path

    from app.services import usda

    skippy = usda._normalize_detail(
        json.loads((Path(__file__).parent / "fixtures" / "usda" / "detail_branded.json").read_text())
    )

    async def fake_get(self, fdc_id):
        return skippy

    monkeypatch.setattr(usda.UsdaClient, "get", fake_get)

    # The Foods page has a listener that reloads the list on this event
    page = client.get("/foods").text
    assert 'hx-trigger="foods-changed from:body"' in page

    r = client.post(f"/foods/import-usda/{skippy.fdc_id}", headers={"HX-Request": "true"})
    assert r.status_code == 200
    assert r.headers["HX-Trigger"] == "foods-changed"

    # The list partial the listener fetches now includes the new food
    rows = client.get("/foods", headers={"HX-Request": "true"}).text
    assert "SKIPPY, NATURAL PEANUT BUTTER SPREAD WITH HONEY" in rows


def _make_chicken_rice(client) -> tuple[int, dict[str, int]]:
    """Chicken & rice, 4 servings: 6 servings chicken (165 kcal) + 4 rice (130 kcal).

    Returns the recipe id and {food name: recipe_ingredient id}.
    """
    from sqlmodel import Session, select

    from app import db as app_db
    from app.models import RecipeIngredient

    client.post("/foods", data={"name": "Chicken", "kcal_per_serving": 165, "fat_per_serving": 3.6, "carbs_per_serving": 0, "protein_per_serving": 31, "sugar_per_serving": 0})
    client.post("/foods", data={"name": "Rice", "kcal_per_serving": 130, "fat_per_serving": 0.3, "carbs_per_serving": 28, "protein_per_serving": 2.7, "sugar_per_serving": 0.1})
    foods = {f["name"]: f for f in client.get("/api/foods").json()}
    r = client.get("/recipes/new", follow_redirects=False)
    recipe_id = int(r.headers["location"].rstrip("/edit").rsplit("/", 1)[-1])
    client.post(f"/recipes/{recipe_id}", data={"name": "Chicken & rice", "servings": 4})
    client.post(f"/recipes/{recipe_id}/ingredients", data={"food_id": foods["Chicken"]["id"], "servings": 6})
    client.post(f"/recipes/{recipe_id}/ingredients", data={"food_id": foods["Rice"]["id"], "servings": 4})
    with Session(app_db.engine) as s:
        ings = s.exec(select(RecipeIngredient).where(RecipeIngredient.recipe_id == recipe_id)).all()
        by_name = {ing.food.name: ing.id for ing in ings}
    return recipe_id, by_name


def _omission_count() -> int:
    from sqlmodel import Session, select

    from app import db as app_db
    from app.models import LogEntryOmission

    with Session(app_db.engine) as s:
        return len(s.exec(select(LogEntryOmission)).all())


def test_omit_fields_lists_recipe_ingredients(client):
    recipe_id, ings = _make_chicken_rice(client)
    html = client.get(f"/recipes/{recipe_id}/omit-fields").text
    assert "Leave out" in html
    for name, ing_id in ings.items():
        assert name in html
        assert f'name="omit" value="{ing_id}"' in html


def test_log_recipe_leaving_out_an_ingredient(client):
    recipe_id, ings = _make_chicken_rice(client)
    today = date.today()
    r = client.post(
        "/log",
        data={
            "date": today.isoformat(),
            "meal_type": "dinner",
            "item": f"r:{recipe_id}",
            "quantity": 1,
            "omit": [ings["Rice"]],
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    html = client.get(f"/day/{today.isoformat()}").text
    # (6*165) / 4 = 247.5 kcal, not the full 377.5
    assert "247.5" in html
    assert "377.5" not in html
    assert "without Rice" in html
    assert _omission_count() == 1


def test_log_rejects_omitting_another_recipes_ingredient(client):
    recipe_id, ings = _make_chicken_rice(client)
    other = client.get("/recipes/new", follow_redirects=False)
    other_id = int(other.headers["location"].rstrip("/edit").rsplit("/", 1)[-1])
    r = client.post(
        "/log",
        data={
            "date": date.today().isoformat(),
            "meal_type": "dinner",
            "item": f"r:{other_id}",
            "quantity": 1,
            "omit": [ings["Rice"]],
        },
        follow_redirects=False,
    )
    assert r.status_code == 400
    assert _omission_count() == 0


def test_omissions_removed_with_entry_and_ingredient(client):
    from sqlmodel import Session, select

    from app import db as app_db
    from app.models import LogEntry

    recipe_id, ings = _make_chicken_rice(client)
    for _ in range(2):
        client.post(
            "/log",
            data={
                "date": date.today().isoformat(),
                "meal_type": "lunch",
                "item": f"r:{recipe_id}",
                "quantity": 1,
                "omit": [ings["Rice"]],
            },
        )
    assert _omission_count() == 2
    with Session(app_db.engine) as s:
        first_id = s.exec(select(LogEntry.id)).first()
    client.post(f"/log/{first_id}/delete")
    assert _omission_count() == 1
    client.post(f"/recipes/{recipe_id}/ingredients/{ings['Rice']}/delete")
    assert _omission_count() == 0
