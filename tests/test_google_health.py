from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
import respx
from sqlmodel import Session, select

from app.config import get_settings
from app.models import (
    Food,
    GoogleAuth,
    GooglePendingDelete,
    LogEntry,
    LogEntryOmission,
    LogKind,
    MealType,
    Recipe,
    RecipeIngredient,
)
from app.services import google_health as gh

CREATE_URL = gh.NUTRITION_LOGS
DELETE_URL = f"{gh.NUTRITION_LOGS}:batchDelete"


def _created(name: str) -> httpx.Response:
    return httpx.Response(200, json={"done": True, "response": {"name": f"users/1/dataTypes/nutrition-log/dataPoints/{name}"}})


@pytest.fixture
def google_on(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "google_client_id", "cid")
    monkeypatch.setattr(s, "google_client_secret", "secret")
    monkeypatch.setattr(s, "tz", "America/New_York")
    monkeypatch.setattr(gh, "_backoff", lambda attempt: None)
    return s


@pytest.fixture
def connected(engine, google_on):
    with Session(engine) as s:
        s.add(
            GoogleAuth(
                refresh_token="rt",
                access_token="at",
                access_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        )
        s.commit()


def _apple(session: Session, **kw) -> Food:
    food = Food(
        name="Apple",
        kcal_per_serving=95,
        fat_per_serving=0.3,
        carbs_per_serving=25,
        protein_per_serving=0.5,
        sugar_per_serving=19,
        **kw,
    )
    session.add(food)
    session.commit()
    session.refresh(food)
    return food


def _log(client, food_id: int, day: date, meal: str = "lunch", qty: float = 1):
    return client.post(
        "/log",
        data={"date": day.isoformat(), "meal_type": meal, "item": f"f:{food_id}", "quantity": qty},
        follow_redirects=False,
    )


# ---------------------------------------------------------------- payload


def test_payload_for_food_backdated(session):
    food = _apple(session, brand="Orchard")
    entry = LogEntry(
        date=date(2026, 7, 4),
        meal_type=MealType.breakfast,
        kind=LogKind.food,
        food_id=food.id,
        quantity=2,
        created_at=datetime(2026, 7, 10, 12, 0, tzinfo=timezone.utc),
    )
    session.add(entry)
    session.commit()
    session.refresh(entry)

    body = gh.build_nutrition_log(entry, "America/New_York")["nutritionLog"]
    assert body["foodDisplayName"] == "Apple (Orchard) (2 servings)"
    assert body["mealType"] == "BREAKFAST"
    assert body["energy"] == {"kcal": 190}
    assert body["totalFat"] == {"grams": 0.6}
    assert body["energyFromFat"] == {"kcal": 5.4}
    assert body["totalCarbohydrate"] == {"grams": 50}
    assert {"nutrient": "PROTEIN", "quantity": {"grams": 1.0}} in body["nutrients"]
    assert {"nutrient": "SUGAR", "quantity": {"grams": 38}} in body["nutrients"]
    # Backdated: 08:00 EDT on the entry's date = 12:00Z
    assert body["interval"]["startTime"] == "2026-07-04T12:00:00Z"
    assert body["interval"]["startUtcOffset"] == "-14400s"
    assert body["interval"]["endTime"] == "2026-07-04T12:15:00Z"


def test_payload_uses_logged_time_when_same_day(session):
    food = _apple(session)
    # Logged at 19:42 local (EST, winter) on the entry's own date.
    entry = LogEntry(
        date=date(2026, 12, 13),
        meal_type=MealType.dinner,
        kind=LogKind.food,
        food_id=food.id,
        food=food,
        quantity=1,
        created_at=datetime(2026, 12, 14, 0, 42, 10, tzinfo=timezone.utc),
    )
    body = gh.build_nutrition_log(entry, "America/New_York")["nutritionLog"]
    assert body["foodDisplayName"] == "Apple"
    assert body["interval"]["startTime"] == "2026-12-14T00:42:10Z"
    assert body["interval"]["startUtcOffset"] == "-18000s"


def test_payload_for_recipe(session):
    food = _apple(session)
    recipe = Recipe(name="Apple crumble", servings=4)
    session.add(recipe)
    session.commit()
    session.add(RecipeIngredient(recipe_id=recipe.id, food_id=food.id, servings=8))
    session.commit()
    entry = LogEntry(
        date=date(2026, 1, 2), meal_type=MealType.snack, kind=LogKind.recipe, recipe_id=recipe.id, quantity=1.5
    )
    session.add(entry)
    session.commit()
    session.refresh(entry)
    body = gh.build_nutrition_log(entry, "America/New_York")["nutritionLog"]
    assert body["foodDisplayName"] == "Apple crumble (1.5 servings)"
    assert body["mealType"] == "SNACK"
    assert body["energy"] == {"kcal": 285}  # 8*95/4 * 1.5
    assert body["interval"]["startTime"] == "2026-01-02T20:00:00Z"  # 15:00 EST


# ---------------------------------------------------------------- feature off / disconnected


def test_feature_off_leaves_logging_unchanged(client, session):
    food = _apple(session)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.route(host="health.googleapis.com")
        assert _log(client, food.id, date.today()).status_code == 303
        assert not route.called
    entry = session.exec(select(LogEntry)).one()
    assert entry.google_sync is None
    assert client.get("/google").status_code == 200


def test_disconnected_does_not_mark_entries(client, session, google_on):
    food = _apple(session)
    _log(client, food.id, date.today())
    assert session.exec(select(LogEntry)).one().google_sync is None


# ---------------------------------------------------------------- mirror


@respx.mock
def test_add_edit_delete_mirror(client, session, connected):
    food = _apple(session)
    create = respx.post(CREATE_URL).mock(side_effect=[_created("a"), _created("b")])
    delete = respx.post(DELETE_URL).mock(return_value=httpx.Response(200, json={"done": True}))

    _log(client, food.id, date.today(), meal="dinner", qty=2)
    entry = session.exec(select(LogEntry)).one()
    assert entry.google_sync == "synced"
    assert entry.google_name.endswith("/a")
    sent = json.loads(create.calls[0].request.content)["nutritionLog"]
    assert sent["mealType"] == "DINNER" and sent["energy"] == {"kcal": 190}
    assert create.calls[0].request.headers["Authorization"] == "Bearer at"

    client.post(f"/log/{entry.id}", data={"quantity": 3}, follow_redirects=False)
    session.refresh(entry)
    assert json.loads(delete.calls[0].request.content) == {"names": ["users/1/dataTypes/nutrition-log/dataPoints/a"]}
    assert entry.google_name.endswith("/b")
    assert json.loads(create.calls[1].request.content)["nutritionLog"]["energy"] == {"kcal": 285}

    client.post(f"/log/{entry.id}/delete", follow_redirects=False)
    assert json.loads(delete.calls[1].request.content) == {"names": ["users/1/dataTypes/nutrition-log/dataPoints/b"]}
    assert session.exec(select(GooglePendingDelete)).all() == []


@respx.mock
def test_quick_log_from_foods_page_is_mirrored(client, session, connected):
    food = _apple(session)
    create = respx.post(CREATE_URL).mock(return_value=_created("q"))
    r = client.post(
        f"/foods/{food.id}/log",
        data={"date": date.today().isoformat(), "meal_type": "lunch", "quantity": 1},
    )
    assert r.status_code == 200
    entry = session.exec(select(LogEntry)).one()
    assert entry.google_sync == "synced"
    assert entry.google_name.endswith("/q")
    assert json.loads(create.calls[0].request.content)["nutritionLog"]["mealType"] == "LUNCH"


@respx.mock
def test_server_error_marks_failed_then_retry(client, session, connected):
    food = _apple(session)
    respx.post(CREATE_URL).mock(
        side_effect=[httpx.Response(500, json={"error": {"code": 500, "message": "boom"}}), _created("z")]
    )
    _log(client, food.id, date.today())
    entry = session.exec(select(LogEntry)).one()
    assert entry.google_sync == "failed"
    assert "boom" in entry.google_error
    assert "Google Health upload failed" in client.get(f"/day/{date.today().isoformat()}").text

    client.post("/google/retry", follow_redirects=False)
    session.refresh(entry)
    assert entry.google_sync == "synced"


@respx.mock
def test_transient_errors_are_retried(client, session, connected):
    food = _apple(session)
    route = respx.post(CREATE_URL).mock(side_effect=[httpx.Response(503), httpx.Response(429), _created("ok")])
    _log(client, food.id, date.today())
    assert route.call_count == 3
    assert session.exec(select(LogEntry)).one().google_sync == "synced"


@respx.mock
def test_failed_delete_is_queued_and_retried(client, session, connected):
    food = _apple(session)
    respx.post(CREATE_URL).mock(return_value=_created("a"))
    delete = respx.post(DELETE_URL).mock(
        side_effect=[httpx.Response(500, json={"error": {"message": "nope"}}), httpx.Response(200, json={})]
    )
    _log(client, food.id, date.today())
    entry = session.exec(select(LogEntry)).one()
    client.post(f"/log/{entry.id}/delete", follow_redirects=False)
    queued = session.exec(select(GooglePendingDelete)).one()
    assert queued.name.endswith("/a") and "nope" in queued.last_error

    client.post("/google/retry", follow_redirects=False)
    session.expire_all()
    assert session.exec(select(GooglePendingDelete)).all() == []
    assert delete.call_count == 2


# ---------------------------------------------------------------- tokens


@respx.mock
def test_expired_access_token_is_refreshed(client, session, connected, engine):
    with Session(engine) as s:
        auth = s.exec(select(GoogleAuth)).one()
        auth.access_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        s.add(auth)
        s.commit()
    token = respx.post(gh.TOKEN_URL).mock(return_value=httpx.Response(200, json={"access_token": "new", "expires_in": 3600}))
    create = respx.post(CREATE_URL).mock(return_value=_created("a"))
    _log(client, _apple(session).id, date.today())
    assert token.called
    assert create.calls[0].request.headers["Authorization"] == "Bearer new"


@respx.mock
def test_invalid_grant_needs_reconnect_and_queues(client, session, connected, engine):
    with Session(engine) as s:
        auth = s.exec(select(GoogleAuth)).one()
        auth.access_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        s.add(auth)
        s.commit()
    respx.post(gh.TOKEN_URL).mock(
        return_value=httpx.Response(400, json={"error": "invalid_grant", "error_description": "Token has been expired or revoked."})
    )
    create = respx.post(CREATE_URL).mock(return_value=_created("a"))
    food = _apple(session)
    _log(client, food.id, date.today())
    entry = session.exec(select(LogEntry)).one()
    assert entry.google_sync == "pending"
    assert not create.called
    with Session(engine) as s:
        assert s.exec(select(GoogleAuth)).one().needs_reconnect
    assert "sign-in expired" in client.get(f"/day/{date.today().isoformat()}").text

    # A second entry while expired: marked pending, no network call at all.
    _log(client, food.id, date.today())
    session.expire_all()
    assert [e.google_sync for e in session.exec(select(LogEntry)).all()] == ["pending", "pending"]


# ---------------------------------------------------------------- OAuth routes


def test_connect_redirects_to_google_with_state(client, google_on):
    r = client.get("/google/connect", follow_redirects=False)
    assert r.status_code == 303
    loc = r.headers["location"]
    assert loc.startswith(gh.AUTH_URL)
    assert "googlehealth.nutrition.writeonly" in loc and "access_type=offline" in loc
    assert "google_oauth_state" in r.cookies


def test_callback_rejects_bad_state(client, google_on):
    client.cookies.set("google_oauth_state", "expected")
    r = client.get("/google/callback?state=wrong&code=x", follow_redirects=False)
    assert r.status_code == 400


@respx.mock
def test_callback_stores_tokens_and_flushes_pending(client, session, google_on, engine):
    food = _apple(session)
    entry = LogEntry(
        date=date.today(), meal_type=MealType.lunch, kind=LogKind.food, food_id=food.id, quantity=1, google_sync="pending"
    )
    session.add(entry)
    session.commit()
    respx.post(gh.TOKEN_URL).mock(
        return_value=httpx.Response(
            200, json={"access_token": "at", "refresh_token": "rt", "expires_in": 3599, "scope": gh.SCOPE}
        )
    )
    respx.post(CREATE_URL).mock(return_value=_created("a"))
    client.cookies.set("google_oauth_state", "s1")
    r = client.get("/google/callback?state=s1&code=abc", follow_redirects=False)
    assert r.headers["location"] == "/google?connected=1"
    with Session(engine) as s:
        assert s.exec(select(GoogleAuth)).one().refresh_token == "rt"
    session.refresh(entry)
    assert entry.google_sync == "synced"


@respx.mock
def test_callback_without_nutrition_scope_errors(client, session, google_on):
    respx.post(gh.TOKEN_URL).mock(
        return_value=httpx.Response(200, json={"access_token": "at", "refresh_token": "rt", "expires_in": 3599, "scope": "openid"})
    )
    client.cookies.set("google_oauth_state", "s1")
    r = client.get("/google/callback?state=s1&code=abc", follow_redirects=False)
    assert r.headers["location"].startswith("/google?error=")
    assert session.exec(select(GoogleAuth)).all() == []


@respx.mock
def test_sync_day_backfills(client, session, connected):
    food = _apple(session)
    day = date(2026, 3, 1)
    for meal in (MealType.breakfast, MealType.dinner):
        session.add(LogEntry(date=day, meal_type=meal, kind=LogKind.food, food_id=food.id, quantity=1))
    session.commit()
    create = respx.post(CREATE_URL).mock(side_effect=[_created("1"), _created("2")])
    r = client.post(f"/google/sync/{day.isoformat()}", follow_redirects=False)
    assert r.status_code == 303
    assert create.call_count == 2
    session.expire_all()
    assert {e.google_sync for e in session.exec(select(LogEntry)).all()} == {"synced"}


def test_display_name_mentions_left_out_ingredients(session):
    bok = Food(name="Bok choy", kcal_per_serving=10)
    noodles = Food(name="Noodles", kcal_per_serving=200)
    recipe = Recipe(name="Chicken Ramen", servings=2)
    session.add_all([bok, noodles, recipe])
    session.commit()
    keep = RecipeIngredient(recipe_id=recipe.id, food_id=noodles.id, servings=2)
    drop = RecipeIngredient(recipe_id=recipe.id, food_id=bok.id, servings=2)
    session.add_all([keep, drop])
    session.commit()
    entry = LogEntry(
        date=date(2026, 12, 12),
        meal_type=MealType.dinner,
        kind=LogKind.recipe,
        recipe_id=recipe.id,
        quantity=1,
        omissions=[LogEntryOmission(recipe_ingredient_id=drop.id)],
    )
    session.add(entry)
    session.commit()
    session.refresh(entry)
    assert gh.display_name(entry) == "Chicken Ramen (without Bok choy)"
    body = gh.build_nutrition_log(entry, "America/New_York")
    assert body["nutritionLog"]["energy"]["kcal"] == 200  # (2*200) / 2, no bok choy
