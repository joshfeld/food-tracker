"""Weight-loss planner: turns a goal weight and date into weekly calorie targets.

How it works, and why:

* Maintenance calories (TDEE) start from the Mifflin-St Jeor equation times an
  activity factor, the most accurate of the common formulas (Frankenfield 2005),
  but still often off by 10%+ for an individual.
* Once there are a few weeks of food logs and weigh-ins, TDEE is back-calculated
  from energy balance: average intake minus the energy in the change of the
  smoothed weight trend. The observed value is blended with the formula by how
  much data there is, and expressed as a ratio to the formula so that it scales
  down as weight drops (expenditure falls with weight; Hall et al. 2011).
* Each week the plan re-solves from the current trend weight: a constant
  percentage loss per week that reaches the goal by the goal date, capped at 1%
  of body weight per week (Helms et al. 2014), never below 1200/1500 kcal
  (AHA/ACC/TOS 2013 guideline).
* Optional diet breaks put one week at maintenance after every N deficit weeks.

The functions here are pure where possible; `build_status` and
`ensure_weekly_target` are the only ones that touch the database.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlmodel import Session, select

from app.models import DailyTarget, LogEntry, TargetSource, WeightEntry, WeightPlan
from app.services.dates import sunday_before
from app.services.nutrition import log_entry_macros

KCAL_PER_KG = 7700.0  # energy in a kilogram of body-weight change (mostly fat)
KG_PER_LB = 0.45359237
CM_PER_IN = 2.54

TREND_ALPHA = 0.1  # daily smoothing factor for the weight trend
TDEE_WINDOW_DAYS = 28
MIN_LOGGED_DAYS = 14
MIN_TREND_SPAN_DAYS = 14
ADAPTATION_BOUNDS = (0.75, 1.25)

MAX_WEEKLY_FRACTION = 0.01  # at most 1% of body weight per week
POST_DEADLINE_FRACTION = 0.005  # pace once the goal date has passed
GOAL_TOLERANCE_KG = 0.1
KCAL_FLOOR = {"female": 1200.0, "male": 1500.0}
MAX_PROJECTION_WEEKS = 260

SEXES = ("male", "female")
UNITS = ("lb", "kg")
ACTIVITY_LEVELS: dict[str, tuple[float, str]] = {
    "sedentary": (1.2, "Sedentary: desk job, little exercise"),
    "light": (1.375, "Light: exercise 1–3 days a week"),
    "moderate": (1.55, "Moderate: exercise 3–5 days a week"),
    "very": (1.725, "Very active: hard exercise 6–7 days a week"),
    "extra": (1.9, "Extra active: physical job plus training"),
}


# ---------- units ----------

def to_kg(value: float, unit: str) -> float:
    return value * KG_PER_LB if unit == "lb" else value


def from_kg(kg: float, unit: str) -> float:
    return kg / KG_PER_LB if unit == "lb" else kg


# ---------- energy expenditure ----------

def age_on(birth: date, day: date) -> int:
    return day.year - birth.year - ((day.month, day.day) < (birth.month, birth.day))


def mifflin_bmr(sex: str, weight_kg: float, height_cm: float, age: int) -> float:
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age
    return base + 5 if sex == "male" else base - 161


def formula_tdee(plan: WeightPlan, weight_kg: float, day: date) -> float:
    bmr = mifflin_bmr(plan.sex, weight_kg, plan.height_cm, age_on(plan.birth_date, day))
    return bmr * ACTIVITY_LEVELS[plan.activity_level][0]


def trend_series(weights: dict[date, float], through: date) -> dict[date, float]:
    """Exponentially smoothed daily weight trend, from the first weigh-in through
    `through`. Days without a weigh-in carry the trend forward."""
    if not weights:
        return {}
    day = min(weights)
    trend = weights[day]
    out: dict[date, float] = {}
    while day <= through:
        w = weights.get(day)
        if w is not None:
            trend += TREND_ALPHA * (w - trend)
        out[day] = trend
        day += timedelta(days=1)
    return out


@dataclass
class ObservedTdee:
    kcal: float
    logged_days: int
    span_days: int


def observed_tdee(
    daily_kcal: dict[date, float], trend: dict[date, float], as_of: date
) -> ObservedTdee | None:
    """Back-calculate TDEE over the last 28 complete days: mean logged intake minus
    the energy of the trend's change. None when there isn't enough data."""
    end = as_of - timedelta(days=1)
    start = end - timedelta(days=TDEE_WINDOW_DAYS - 1)
    logged = [k for d, k in daily_kcal.items() if start <= d <= end and k > 0]
    if len(logged) < MIN_LOGGED_DAYS or end not in trend:
        return None
    base = max(start - timedelta(days=1), min(trend))
    span = (end - base).days
    if span < MIN_TREND_SPAN_DAYS:
        return None
    delta_kg = trend[end] - trend[base]
    kcal = sum(logged) / len(logged) - delta_kg * KCAL_PER_KG / span
    return ObservedTdee(kcal=kcal, logged_days=len(logged), span_days=span)


@dataclass
class TdeeEstimate:
    formula: float
    observed: ObservedTdee | None
    confidence: float  # 0 = formula only, 1 = fully from your data
    ratio: float  # estimate / formula, applied to future weights
    kcal: float


def estimate_tdee(
    plan: WeightPlan, weight_kg: float, day: date, observed: ObservedTdee | None
) -> TdeeEstimate:
    formula = formula_tdee(plan, weight_kg, day)
    if observed is None:
        confidence, blended = 0.0, formula
    else:
        confidence = min(1.0, observed.logged_days / TDEE_WINDOW_DAYS)
        blended = confidence * observed.kcal + (1 - confidence) * formula
    lo, hi = ADAPTATION_BOUNDS
    ratio = min(hi, max(lo, blended / formula))
    return TdeeEstimate(formula, observed, confidence, ratio, ratio * formula)


# ---------- weekly schedule ----------

def plan_week_index(plan: WeightPlan, day: date) -> int:
    """Weeks since the plan started; the (possibly partial) first week is 0."""
    return (sunday_before(day) - sunday_before(plan.start_date)).days // 7


def is_break_week(plan: WeightPlan, day: date) -> bool:
    if not plan.diet_breaks:
        return False
    every = plan.diet_break_every_weeks
    i = plan_week_index(plan, day)
    return i >= 0 and i % (every + 1) == every


def deficit_weeks_left(plan: WeightPlan, day: date) -> int:
    """Non-break weeks from day's week up to the goal date."""
    ws, n = sunday_before(day), 0
    while ws < plan.goal_date:
        if not is_break_week(plan, ws):
            n += 1
        ws += timedelta(days=7)
    return n


@dataclass
class MacroTargets:
    kcal: float
    fat_g: float
    carbs_g: float
    protein_g: float
    sugar_g: float


def macro_targets(plan: WeightPlan, kcal: float) -> MacroTargets:
    protein = plan.protein_g_per_kg * plan.goal_weight_kg
    fat = kcal * plan.fat_pct / 100 / 9
    carbs = max(0.0, kcal - protein * 4 - fat * 9) / 4
    sugar = kcal * plan.sugar_pct / 100 / 4
    return MacroTargets(
        kcal=kcal, fat_g=round(fat), carbs_g=round(carbs), protein_g=round(protein), sugar_g=round(sugar)
    )


@dataclass
class WeekTarget:
    day: date  # the day this was computed for (a week start, or today)
    week_start: date
    mode: str  # "deficit" | "break" | "maintain"
    kcal: float
    macros: MacroTargets
    weight_kg: float  # trend weight at the start of the week
    maintenance_kcal: float
    weekly_fraction: float = 0.0  # planned loss as a share of body weight
    weekly_loss_kg: float = 0.0  # loss expected at this week's calories
    capped: bool = False  # the 1%/week cap applied
    floored: bool = False  # the minimum-calorie floor applied
    past_goal_date: bool = False
    deficit_weeks_left: int = 0


def week_target(plan: WeightPlan, day: date, weight_kg: float, ratio: float) -> WeekTarget:
    """The calorie target for day's week, starting from weight_kg."""
    floor = KCAL_FLOOR.get(plan.sex, 1200.0)
    maintenance = ratio * formula_tdee(plan, weight_kg, day)
    n = deficit_weeks_left(plan, day)
    common = dict(day=day, week_start=sunday_before(day), weight_kg=weight_kg, deficit_weeks_left=n)

    if weight_kg <= plan.goal_weight_kg + GOAL_TOLERANCE_KG or is_break_week(plan, day):
        mode = "maintain" if weight_kg <= plan.goal_weight_kg + GOAL_TOLERANCE_KG else "break"
        kcal = _round10(max(floor, maintenance))
        return WeekTarget(mode=mode, kcal=kcal, macros=macro_targets(plan, kcal),
                          maintenance_kcal=maintenance, **common)

    past = n == 0
    p = POST_DEADLINE_FRACTION if past else 1 - (plan.goal_weight_kg / weight_kg) ** (1 / n)
    capped = p > MAX_WEEKLY_FRACTION
    p = min(p, MAX_WEEKLY_FRACTION)
    # Expenditure over the week, at the week's midpoint weight
    mid_maintenance = ratio * formula_tdee(plan, weight_kg * (1 - p / 2), day)
    raw = mid_maintenance - weight_kg * p * KCAL_PER_KG / 7
    floored = raw < floor
    kcal_exact = max(raw, floor)
    kcal = _round10(kcal_exact)
    return WeekTarget(
        mode="deficit", kcal=kcal, macros=macro_targets(plan, kcal), maintenance_kcal=maintenance,
        weekly_fraction=p, weekly_loss_kg=(mid_maintenance - kcal_exact) * 7 / KCAL_PER_KG,
        capped=capped, floored=floored, past_goal_date=past, **common,
    )


def project_path(plan: WeightPlan, day: date, weight_kg: float, ratio: float) -> list[WeekTarget]:
    """Simulate the plan week by week until the goal weight is reached."""
    weeks: list[WeekTarget] = []
    w, d = weight_kg, day
    for _ in range(MAX_PROJECTION_WEEKS):
        wt = week_target(plan, d, w, ratio)
        weeks.append(wt)
        if wt.mode == "maintain":
            break
        w -= wt.weekly_loss_kg
        d = sunday_before(d) + timedelta(days=7)
    return weeks


def _round10(x: float) -> float:
    return float(round(x / 10) * 10)


# ---------- database ----------

def get_plan(session: Session) -> WeightPlan | None:
    return session.exec(select(WeightPlan)).first()


def get_active_plan(session: Session) -> WeightPlan | None:
    return session.exec(select(WeightPlan).where(WeightPlan.active == True)).first()  # noqa: E712


def load_weights(session: Session) -> dict[date, float]:
    return {e.date: e.weight_kg for e in session.exec(select(WeightEntry))}


def upsert_weight(session: Session, day: date, weight_kg: float) -> WeightEntry:
    entry = session.exec(select(WeightEntry).where(WeightEntry.date == day)).first()
    entry = entry or WeightEntry(date=day, weight_kg=weight_kg)
    entry.weight_kg = weight_kg
    session.add(entry)
    session.commit()
    return entry


def daily_kcal(session: Session, start: date, end: date) -> dict[date, float]:
    out: dict[date, float] = {}
    entries = session.exec(select(LogEntry).where(LogEntry.date >= start).where(LogEntry.date <= end))
    for e in entries:
        out[e.date] = out.get(e.date, 0.0) + log_entry_macros(e).kcal
    return out


@dataclass
class PlanStatus:
    plan: WeightPlan
    today: date
    weights: dict[date, float]
    trend: dict[date, float]
    current_kg: float
    tdee: TdeeEstimate
    week: WeekTarget
    path: list[WeekTarget]
    finish_date: date | None


def build_status(session: Session, plan: WeightPlan, today: date) -> PlanStatus:
    weights = load_weights(session)
    trend = trend_series(weights, today)
    current = trend.get(today, plan.start_weight_kg)
    intake = daily_kcal(session, today - timedelta(days=TDEE_WINDOW_DAYS + 1), today - timedelta(days=1))
    tdee = estimate_tdee(plan, current, today, observed_tdee(intake, trend, today))
    path = project_path(plan, today, current, tdee.ratio)
    finish = next(
        (w.day for w in path if w.weight_kg <= plan.goal_weight_kg + GOAL_TOLERANCE_KG), None
    )
    return PlanStatus(plan, today, weights, trend, current, tdee, path[0], path, finish)


def write_plan_target(session: Session, week: WeekTarget, effective_from: date) -> DailyTarget:
    """Save week's target as a DailyTarget starting effective_from (replacing any
    target that starts that same day)."""
    target = session.exec(select(DailyTarget).where(DailyTarget.effective_from == effective_from)).first()
    if target is None:
        target = DailyTarget(effective_from=effective_from, kcal=0, fat_g=0, carbs_g=0, protein_g=0, sugar_g=0)
    m = week.macros
    target.kcal, target.fat_g, target.carbs_g = m.kcal, m.fat_g, m.carbs_g
    target.protein_g, target.sugar_g = m.protein_g, m.sugar_g
    target.source = (TargetSource.plan_break if week.mode == "break" else TargetSource.plan).value
    session.add(target)
    session.commit()
    session.refresh(target)
    return target


def ensure_weekly_target(session: Session, today: date) -> DailyTarget | None:
    """The weekly check-in. If a plan is active and nothing has set a target since
    this week started, save the plan's target from today. Runs lazily on page
    loads, so it happens at the first visit of each week; calling it again does
    nothing. A target set by hand this week stays until next week."""
    plan = get_active_plan(session)
    if plan is None:
        return None
    week_start = sunday_before(today)
    if session.exec(select(DailyTarget).where(DailyTarget.effective_from >= week_start)).first():
        return None
    return write_plan_target(session, build_status(session, plan, today).week, today)
