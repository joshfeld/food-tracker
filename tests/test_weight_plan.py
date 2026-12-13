from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlmodel import select

from app.models import DailyTarget, Food, LogEntry, LogKind, MealType, WeightEntry, WeightPlan
from app.services import weight_plan as wp
from app.services.dates import sunday_before

TODAY = date(2026, 12, 16)  # a Wednesday


def make_plan(**kw) -> WeightPlan:
    base = dict(
        sex="male", birth_date=date(1985, 6, 1), height_cm=180, activity_level="light", unit="lb",
        start_date=TODAY, start_weight_kg=100, goal_weight_kg=90, goal_date=TODAY + timedelta(weeks=52),
    )
    base.update(kw)
    return WeightPlan(**base)


# ---------- formulas ----------

def test_mifflin_known_values():
    assert wp.mifflin_bmr("male", 80, 180, 30) == pytest.approx(1780)
    assert wp.mifflin_bmr("female", 60, 165, 25) == pytest.approx(1345.25)


def test_age_on_birthday_boundary():
    assert wp.age_on(date(1990, 12, 17), date(2026, 12, 16)) == 35
    assert wp.age_on(date(1990, 12, 16), date(2026, 12, 16)) == 36


def test_unit_round_trip():
    assert wp.from_kg(wp.to_kg(200, "lb"), "lb") == pytest.approx(200)
    assert wp.to_kg(80, "kg") == 80


# ---------- trend ----------

def test_trend_smooths_and_carries_over_gaps():
    d0 = date(2026, 1, 1)
    trend = wp.trend_series({d0: 100.0, d0 + timedelta(days=3): 90.0}, d0 + timedelta(days=4))
    assert trend[d0] == 100.0
    assert trend[d0 + timedelta(days=2)] == 100.0  # no weigh-in: carried forward
    assert trend[d0 + timedelta(days=3)] == pytest.approx(99.0)  # 100 + 0.1 * (90 - 100)
    assert trend[d0 + timedelta(days=4)] == pytest.approx(99.0)


def test_trend_empty():
    assert wp.trend_series({}, TODAY) == {}


# ---------- observed TDEE ----------

def _steady_loss(days: int, kg_per_week: float, start_kg: float = 100.0) -> dict[date, float]:
    first = TODAY - timedelta(days=days)
    return {first + timedelta(days=i): start_kg - kg_per_week / 7 * i for i in range(days)}


def test_observed_tdee_from_intake_and_trend():
    weights = _steady_loss(90, 0.5)
    trend = wp.trend_series(weights, TODAY)
    intake = {TODAY - timedelta(days=i): 2000.0 for i in range(1, 29)}
    obs = wp.observed_tdee(intake, trend, TODAY)
    assert obs is not None
    assert obs.logged_days == 28
    # 0.5 kg/week = 550 kcal/day of stored energy on top of 2000 eaten
    assert obs.kcal == pytest.approx(2550, abs=10)


def test_observed_tdee_needs_enough_data():
    trend = wp.trend_series(_steady_loss(90, 0.5), TODAY)
    few_logs = {TODAY - timedelta(days=i): 2000.0 for i in range(1, 10)}
    assert wp.observed_tdee(few_logs, trend, TODAY) is None
    short_trend = wp.trend_series(_steady_loss(7, 0.5), TODAY)
    logs = {TODAY - timedelta(days=i): 2000.0 for i in range(1, 29)}
    assert wp.observed_tdee(logs, short_trend, TODAY) is None


def test_estimate_blends_by_confidence_and_clamps():
    plan = make_plan()
    formula = wp.formula_tdee(plan, 100, TODAY)
    none = wp.estimate_tdee(plan, 100, TODAY, None)
    assert none.kcal == pytest.approx(formula) and none.ratio == 1.0

    half = wp.estimate_tdee(plan, 100, TODAY, wp.ObservedTdee(formula * 1.1, 14, 28))
    assert half.confidence == 0.5
    assert half.kcal == pytest.approx(formula * 1.05)

    wild = wp.estimate_tdee(plan, 100, TODAY, wp.ObservedTdee(formula * 3, 28, 28))
    assert wild.ratio == wp.ADAPTATION_BOUNDS[1]


# ---------- weekly targets ----------

def test_deficit_week_reaches_goal_geometrically():
    plan = make_plan()
    wk = wp.week_target(plan, TODAY, 100, 1.0)
    n = wp.deficit_weeks_left(plan, TODAY)
    assert wk.mode == "deficit"
    assert wk.weekly_fraction == pytest.approx(1 - 0.9 ** (1 / n))
    assert not wk.capped and not wk.floored
    assert wk.kcal < wk.maintenance_kcal
    assert wk.kcal % 10 == 0


def test_target_steps_down_as_weight_falls():
    path = wp.project_path(make_plan(), TODAY, 100, 1.0)
    deficit = [w for w in path if w.mode == "deficit"]
    assert deficit[0].kcal > deficit[-1].kcal
    assert path[-1].mode == "maintain"


def test_aggressive_goal_is_capped_and_finish_moves_out():
    plan = make_plan(goal_weight_kg=80, goal_date=TODAY + timedelta(weeks=8))
    wk = wp.week_target(plan, TODAY, 100, 1.0)
    assert wk.capped and wk.weekly_fraction == wp.MAX_WEEKLY_FRACTION
    path = wp.project_path(plan, TODAY, 100, 1.0)
    finish = next(w.day for w in path if w.mode == "maintain")
    assert finish > plan.goal_date


def test_floor_applies():
    plan = make_plan(sex="female", height_cm=155, activity_level="sedentary", goal_weight_kg=50,
                     goal_date=TODAY + timedelta(weeks=20))
    wk = wp.week_target(plan, TODAY, 60, 1.0)
    assert wk.floored and wk.kcal == wp.KCAL_FLOOR["female"]


def test_goal_reached_switches_to_maintenance():
    plan = make_plan()
    wk = wp.week_target(plan, TODAY, 89.5, 1.0)
    assert wk.mode == "maintain"
    assert wk.kcal == pytest.approx(round(wk.maintenance_kcal / 10) * 10)


def test_past_goal_date_continues_gently():
    plan = make_plan(goal_date=TODAY - timedelta(days=3), start_date=TODAY - timedelta(weeks=30))
    wk = wp.week_target(plan, TODAY, 95, 1.0)
    assert wk.past_goal_date and wk.weekly_fraction == wp.POST_DEADLINE_FRACTION


def test_macro_split_adds_up():
    plan = make_plan()
    m = wp.macro_targets(plan, 2200)
    assert m.protein_g == round(1.6 * 90)
    assert m.protein_g * 4 + m.fat_g * 9 + m.carbs_g * 4 == pytest.approx(2200, abs=12)
    assert m.sugar_g == round(2200 * 0.10 / 4)


# ---------- diet breaks ----------

def test_break_schedule_every_three():
    plan = make_plan(diet_breaks=True, diet_break_every_weeks=3)
    start = sunday_before(TODAY)
    breaks = [i for i in range(12) if wp.is_break_week(plan, start + timedelta(weeks=i))]
    assert breaks == [3, 7, 11]


def test_breaks_off_by_default():
    plan = make_plan()
    assert not any(wp.is_break_week(plan, TODAY + timedelta(weeks=i)) for i in range(20))


def test_break_week_targets_maintenance():
    plan = make_plan(diet_breaks=True, diet_break_every_weeks=3)
    wk = wp.week_target(plan, sunday_before(TODAY) + timedelta(weeks=3), 99, 1.0)
    assert wk.mode == "break"
    assert wk.kcal == pytest.approx(round(wk.maintenance_kcal / 10) * 10)


def test_breaks_deepen_the_other_weeks():
    plain = wp.week_target(make_plan(), TODAY, 100, 1.0)
    with_breaks = wp.week_target(make_plan(diet_breaks=True), TODAY, 100, 1.0)
    assert with_breaks.weekly_fraction > plain.weekly_fraction
    assert with_breaks.kcal < plain.kcal


def test_projection_with_breaks_still_finishes_on_time():
    plan = make_plan(diet_breaks=True)
    path = wp.project_path(plan, TODAY, 100, 1.0)
    assert any(w.mode == "break" for w in path)
    finish = next(w.day for w in path if w.mode == "maintain")
    assert finish <= plan.goal_date + timedelta(days=7)


# ---------- weekly check-in ----------

def _save_plan(session, **kw) -> WeightPlan:
    plan = make_plan(**kw)
    session.add(plan)
    session.add(WeightEntry(date=TODAY, weight_kg=100))
    session.commit()
    return plan


def test_ensure_weekly_target_is_idempotent(session):
    _save_plan(session)
    first = wp.ensure_weekly_target(session, TODAY)
    assert first is not None and first.source == "plan" and first.effective_from == TODAY
    assert wp.ensure_weekly_target(session, TODAY) is None
    assert len(session.exec(select(DailyTarget)).all()) == 1


def test_ensure_weekly_target_respects_manual_override(session):
    _save_plan(session)
    session.add(DailyTarget(effective_from=sunday_before(TODAY), kcal=2500, fat_g=1, carbs_g=1,
                            protein_g=1, sugar_g=1, source="manual"))
    session.commit()
    assert wp.ensure_weekly_target(session, TODAY) is None
    # Next week the plan takes over again
    next_week = sunday_before(TODAY) + timedelta(days=7)
    t = wp.ensure_weekly_target(session, next_week)
    assert t is not None and t.source == "plan" and t.effective_from == next_week


def test_ensure_weekly_target_writes_break_week(session):
    _save_plan(session, diet_breaks=True, diet_break_every_weeks=3)
    break_week = sunday_before(TODAY) + timedelta(weeks=3)
    t = wp.ensure_weekly_target(session, break_week)
    assert t is not None and t.source == "plan_break"


def test_ensure_weekly_target_without_plan(session):
    assert wp.ensure_weekly_target(session, TODAY) is None


def test_build_status_uses_logged_intake(session):
    plan = _save_plan(session)
    food = Food(name="Meal", kcal_per_serving=1000)
    session.add(food)
    session.commit()
    for day, kg in _steady_loss(60, 0.5).items():
        session.merge(WeightEntry(date=day, weight_kg=kg))
    for i in range(1, 29):
        session.add(LogEntry(date=TODAY - timedelta(days=i), meal_type=MealType.lunch, kind=LogKind.food,
                             food_id=food.id, quantity=2))
    session.commit()
    status = wp.build_status(session, plan, TODAY)
    assert status.tdee.observed is not None
    assert status.tdee.confidence == 1.0
    assert status.tdee.observed.kcal == pytest.approx(2550, abs=40)
