from __future__ import annotations

from datetime import date as date_cls
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session, select

from app.db import get_session
from app.deps import templates, today_local
from app.models import DailyTarget, TargetSource, WeightEntry, WeightPlan
from app.services import weight_plan as wp
from app.services.dates import sunday_before
from app.services.weight_chart import build_chart

router = APIRouter()


def get_target_for(session: Session, day: date_cls) -> DailyTarget | None:
    stmt = (
        select(DailyTarget)
        .where(DailyTarget.effective_from <= day)
        .order_by(DailyTarget.effective_from.desc())  # type: ignore[attr-defined]
        .limit(1)
    )
    return session.exec(stmt).first()


def _plan_form_values(plan: WeightPlan | None) -> dict:
    """Values to prefill the plan form with."""
    if plan is None:
        return {"unit": "lb", "activity_level": "light", "protein_g_per_kg": 1.6, "fat_pct": 30,
                "sugar_pct": 10, "diet_breaks": False, "diet_break_every_weeks": 3}
    u = plan.unit
    height = plan.height_cm / wp.CM_PER_IN if u == "lb" else plan.height_cm
    return {
        "sex": plan.sex, "birth_date": plan.birth_date.isoformat(), "height": round(height, 1),
        "activity_level": plan.activity_level, "unit": u,
        "goal_weight": round(wp.from_kg(plan.goal_weight_kg, u), 1), "goal_date": plan.goal_date.isoformat(),
        "protein_g_per_kg": plan.protein_g_per_kg, "fat_pct": plan.fat_pct, "sugar_pct": plan.sugar_pct,
        "diet_breaks": plan.diet_breaks, "diet_break_every_weeks": plan.diet_break_every_weeks,
    }


def _render(request: Request, session: Session, *, form: dict | None = None,
            errors: list[str] | None = None, status_code: int = 200):
    today = today_local()
    history = list(
        session.exec(select(DailyTarget).order_by(DailyTarget.effective_from.desc()))  # type: ignore[attr-defined]
    )
    plan = wp.get_plan(session)
    active = plan if plan and plan.active else None
    ctx: dict = {
        "request": request, "history": history, "current": history[0] if history else None,
        "today": today, "plan": active, "form": form or _plan_form_values(plan),
        "errors": errors or [], "activity_levels": wp.ACTIVITY_LEVELS,
        "max_weekly_pct": wp.MAX_WEEKLY_FRACTION * 100,
    }
    if active:
        status = wp.build_status(session, active, today)
        unit = active.unit
        active_target = get_target_for(session, today)
        deficit = [w for w in status.path if w.mode == "deficit"]
        recent = session.exec(
            select(WeightEntry).order_by(WeightEntry.date.desc()).limit(7)  # type: ignore[attr-defined]
        )
        ctx.update({
            "status": status,
            "unit": unit,
            "u": lambda kg: wp.from_kg(kg, unit),
            "chart": build_chart(status),
            "active_target": active_target,
            "manual_override": active_target is not None
                and active_target.source == TargetSource.manual.value
                and active_target.effective_from >= sunday_before(today),
            "kcal_first": deficit[0].kcal if deficit else None,
            "kcal_last": deficit[-1].kcal if deficit else None,
            "next_week": sunday_before(today) + timedelta(days=7),
            "recent_weights": [
                {"date": e.date, "value": wp.from_kg(e.weight_kg, unit), "id": e.id} for e in recent
            ],
            "goal_pct_now": (1 - active.goal_weight_kg / status.current_kg) * 100,
        })
    return templates.TemplateResponse("pages/targets.html", ctx, status_code=status_code)


@router.get("/targets", response_class=HTMLResponse)
def show_targets(request: Request, session: Session = Depends(get_session)):
    wp.ensure_weekly_target(session, today_local())
    return _render(request, session)


@router.post("/targets")
def set_target(
    effective_from: date_cls = Form(...),
    kcal: float = Form(...),
    fat_g: float = Form(...),
    carbs_g: float = Form(...),
    protein_g: float = Form(...),
    sugar_g: float = Form(...),
    session: Session = Depends(get_session),
):
    existing = session.exec(
        select(DailyTarget).where(DailyTarget.effective_from == effective_from)
    ).first()
    target = existing or DailyTarget(effective_from=effective_from, kcal=0, fat_g=0, carbs_g=0, protein_g=0, sugar_g=0)
    target.kcal, target.fat_g, target.carbs_g = kcal, fat_g, carbs_g
    target.protein_g, target.sugar_g = protein_g, sugar_g
    target.source = TargetSource.manual.value
    session.add(target)
    session.commit()
    return RedirectResponse("/targets", status_code=303)


def _float(raw: str) -> float | None:
    try:
        return float(raw) if raw.strip() else None
    except ValueError:
        return None


@router.post("/targets/plan", response_class=HTMLResponse)
def save_plan(
    request: Request,
    sex: str = Form(...),
    birth_date: date_cls = Form(...),
    height: float = Form(...),
    activity_level: str = Form(...),
    unit: str = Form(...),
    current_weight: str = Form(""),
    goal_weight: float = Form(...),
    goal_date: date_cls = Form(...),
    protein_g_per_kg: float = Form(1.6),
    fat_pct: float = Form(30),
    sugar_pct: float = Form(10),
    diet_breaks: str | None = Form(None),
    diet_break_every_weeks: int = Form(3),
    session: Session = Depends(get_session),
):
    today = today_local()
    plan = wp.get_plan(session)
    restarting = plan is None or not plan.active
    form = {
        "sex": sex, "birth_date": birth_date.isoformat(), "height": height, "activity_level": activity_level,
        "unit": unit, "current_weight": current_weight, "goal_weight": goal_weight,
        "goal_date": goal_date.isoformat(), "protein_g_per_kg": protein_g_per_kg, "fat_pct": fat_pct,
        "sugar_pct": sugar_pct, "diet_breaks": diet_breaks is not None,
        "diet_break_every_weeks": diet_break_every_weeks,
    }

    errors: list[str] = []
    if sex not in wp.SEXES:
        errors.append("Choose a sex for the metabolic-rate formula.")
    if activity_level not in wp.ACTIVITY_LEVELS:
        errors.append("Choose an activity level.")
    if unit not in wp.UNITS:
        errors.append("Choose pounds or kilograms.")
        unit = "kg"
    if not 18 <= wp.age_on(birth_date, today) <= 100:
        errors.append("The planner's formulas and guidelines are for adults aged 18 and over.")
    height_cm = height * wp.CM_PER_IN if unit == "lb" else height
    if not 120 <= height_cm <= 250:
        errors.append("Height looks off. Use inches for pounds, centimeters for kilograms.")

    current_raw = _float(current_weight)
    if current_weight.strip() and current_raw is None:
        errors.append("Current weight must be a number.")
    current_kg = wp.to_kg(current_raw, unit) if current_raw is not None else None
    weights = wp.load_weights(session)
    if current_kg is None:
        if not weights:
            errors.append("Enter your current weight.")
        else:
            current_kg = wp.trend_series(weights, today).get(today)
    goal_kg = wp.to_kg(goal_weight, unit)
    for label, kg in (("Current weight", current_kg), ("Goal weight", goal_kg)):
        if kg is not None and not 30 <= kg <= 350:
            errors.append(f"{label} looks off. Check the unit.")
    if current_kg is not None and goal_kg >= current_kg:
        errors.append("The goal weight must be below your current weight.")
    if goal_date < today + timedelta(days=14):
        errors.append("Pick a goal date at least two weeks away.")
    if not 0.8 <= protein_g_per_kg <= 3.0:
        errors.append("Protein should be between 0.8 and 3.0 g per kg of goal weight.")
    if not 15 <= fat_pct <= 45:
        errors.append("Fat should be between 15% and 45% of calories.")
    if not 0 <= sugar_pct <= 25:
        errors.append("Sugar should be between 0% and 25% of calories.")
    if not 2 <= diet_break_every_weeks <= 12:
        errors.append("Diet breaks can come every 2 to 12 weeks.")
    if errors:
        return _render(request, session, form=form, errors=errors, status_code=400)

    if current_raw is not None:
        wp.upsert_weight(session, today, current_kg)
    plan = plan or WeightPlan(sex=sex, birth_date=birth_date, height_cm=height_cm, activity_level=activity_level,
                              start_date=today, start_weight_kg=current_kg, goal_weight_kg=goal_kg,
                              goal_date=goal_date)
    if restarting:
        plan.start_date, plan.start_weight_kg, plan.active = today, current_kg, True
    plan.sex, plan.birth_date, plan.height_cm = sex, birth_date, height_cm
    plan.activity_level, plan.unit = activity_level, unit
    plan.goal_weight_kg, plan.goal_date = goal_kg, goal_date
    plan.protein_g_per_kg, plan.fat_pct, plan.sugar_pct = protein_g_per_kg, fat_pct, sugar_pct
    plan.diet_breaks, plan.diet_break_every_weeks = diet_breaks is not None, diet_break_every_weeks
    plan.updated_at = datetime.now(timezone.utc)
    session.add(plan)
    session.commit()
    session.refresh(plan)

    wp.write_plan_target(session, wp.build_status(session, plan, today).week, today)
    return RedirectResponse("/targets", status_code=303)


@router.post("/targets/plan/apply")
def apply_plan(session: Session = Depends(get_session)):
    """Replace a manual override with the plan's target, from today."""
    plan = wp.get_active_plan(session)
    if plan:
        today = today_local()
        wp.write_plan_target(session, wp.build_status(session, plan, today).week, today)
    return RedirectResponse("/targets", status_code=303)


@router.post("/targets/plan/stop")
def stop_plan(session: Session = Depends(get_session)):
    plan = wp.get_active_plan(session)
    if plan:
        plan.active = False
        session.add(plan)
        session.commit()
    return RedirectResponse("/targets", status_code=303)
