from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlmodel import Session, select

from app.models import DailyTarget, WeightEntry, WeightPlan
from app.routers import history, pages, targets
from app.services import weight_plan as wp

TODAY = date(2026, 12, 16)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    for mod in (targets, pages, history):
        monkeypatch.setattr(mod, "today_local", lambda: TODAY)


PLAN_FORM = {
    "unit": "lb", "sex": "male", "birth_date": "1985-06-01", "height": "70", "activity_level": "light",
    "current_weight": "220", "goal_weight": "190", "goal_date": (TODAY + timedelta(weeks=52)).isoformat(),
    "protein_g_per_kg": "1.6", "fat_pct": "30", "sugar_pct": "10", "diet_break_every_weeks": "3",
}


def test_targets_page_without_plan(client):
    r = client.get("/targets")
    assert r.status_code == 200
    assert "Plan a goal weight" in r.text
    assert "Create plan" in r.text


def test_create_plan_writes_target_and_weigh_in(client, engine):
    r = client.post("/targets/plan", data=PLAN_FORM, follow_redirects=False)
    assert r.status_code == 303
    with Session(engine) as s:
        plan = s.exec(select(WeightPlan)).one()
        assert plan.active and plan.start_date == TODAY
        assert plan.goal_weight_kg == pytest.approx(190 * wp.KG_PER_LB)
        assert plan.height_cm == pytest.approx(70 * 2.54)
        entry = s.exec(select(WeightEntry)).one()
        assert entry.date == TODAY and entry.weight_kg == pytest.approx(220 * wp.KG_PER_LB)
        target = s.exec(select(DailyTarget)).one()
        assert target.effective_from == TODAY and target.source == "plan"
        assert 1500 <= target.kcal < 3000

    r = client.get("/targets")
    assert r.status_code == 200
    assert "Weight-loss plan" in r.text
    assert "Week-by-week projection" in r.text
    assert "data-chart" in r.text
    assert "badge--plan" in r.text


def test_plan_validation_errors(client, engine):
    bad = PLAN_FORM | {"goal_weight": "230"}
    r = client.post("/targets/plan", data=bad)
    assert r.status_code == 400
    assert "goal weight must be below" in r.text
    with Session(engine) as s:
        assert s.exec(select(WeightPlan)).first() is None


def test_plan_with_diet_breaks(client, engine):
    r = client.post("/targets/plan", data=PLAN_FORM | {"diet_breaks": "on"}, follow_redirects=False)
    assert r.status_code == 303
    with Session(engine) as s:
        assert s.exec(select(WeightPlan)).one().diet_breaks is True
    assert "Diet break" in client.get("/targets").text


def test_edit_plan_keeps_start_and_optional_weight(client, engine):
    client.post("/targets/plan", data=PLAN_FORM)
    r = client.post("/targets/plan", data=PLAN_FORM | {"current_weight": "", "goal_weight": "185"},
                    follow_redirects=False)
    assert r.status_code == 303
    with Session(engine) as s:
        plan = s.exec(select(WeightPlan)).one()
        assert plan.goal_weight_kg == pytest.approx(185 * wp.KG_PER_LB)
        assert plan.start_weight_kg == pytest.approx(220 * wp.KG_PER_LB)
        assert len(s.exec(select(WeightEntry)).all()) == 1


def test_manual_override_survives_reload_then_apply(client, engine):
    client.post("/targets/plan", data=PLAN_FORM)
    client.post("/targets", data={"effective_from": TODAY.isoformat(), "kcal": 2500, "fat_g": 80,
                                  "carbs_g": 250, "protein_g": 150, "sugar_g": 50})
    r = client.get("/targets")
    assert "You set this week's target by hand" in r.text
    client.get(f"/day/{TODAY.isoformat()}")
    with Session(engine) as s:
        t = s.exec(select(DailyTarget)).one()
        assert t.source == "manual" and t.kcal == 2500

    client.post("/targets/plan/apply")
    with Session(engine) as s:
        assert s.exec(select(DailyTarget)).one().source == "plan"


def test_stop_plan(client, engine):
    client.post("/targets/plan", data=PLAN_FORM)
    client.post("/targets/plan/stop")
    with Session(engine) as s:
        assert s.exec(select(WeightPlan)).one().active is False
    assert "Plan a goal weight" in client.get("/targets").text


def test_log_weight_htmx_and_update(client, engine):
    r = client.post("/weight", data={"date": TODAY.isoformat(), "weight": "200"}, headers={"HX-Request": "true"})
    assert r.status_code == 200
    assert 'id="weight-card"' in r.text
    assert "200.0" in r.text
    client.post("/weight", data={"date": TODAY.isoformat(), "weight": "199.4"})
    with Session(engine) as s:
        entries = s.exec(select(WeightEntry)).all()
        assert len(entries) == 1
        assert wp.from_kg(entries[0].weight_kg, "lb") == pytest.approx(199.4)


def test_log_weight_rejects_nonsense(client, engine):
    r = client.post("/weight", data={"date": TODAY.isoformat(), "weight": "5"}, headers={"HX-Request": "true"})
    assert "look like a weight in lb" in r.text
    with Session(engine) as s:
        assert s.exec(select(WeightEntry)).first() is None


def test_delete_weight(client, engine):
    client.post("/weight", data={"date": TODAY.isoformat(), "weight": "200"})
    with Session(engine) as s:
        entry_id = s.exec(select(WeightEntry)).one().id
    r = client.post(f"/weight/{entry_id}/delete", follow_redirects=False)
    assert r.status_code == 303
    with Session(engine) as s:
        assert s.exec(select(WeightEntry)).first() is None


def test_day_page_shows_weight_card(client):
    r = client.get(f"/day/{TODAY.isoformat()}")
    assert r.status_code == 200
    assert 'id="weight-card"' in r.text
    assert "Set up a weight-loss plan" in r.text


def test_day_and_history_trigger_weekly_check_in(client, engine):
    client.post("/targets/plan", data=PLAN_FORM)
    with Session(engine) as s:
        s.delete(s.exec(select(DailyTarget)).one())
        s.commit()
    assert client.get("/history").status_code == 200
    with Session(engine) as s:
        assert s.exec(select(DailyTarget)).one().source == "plan"
