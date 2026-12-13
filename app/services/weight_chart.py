"""Geometry for the weight-plan chart (rendered as inline SVG by
templates/partials/weight_chart.html). Everything is computed here so the
template only draws."""
from __future__ import annotations

import math
from datetime import date, timedelta

from app.services.dates import sunday_before
from app.services.weight_plan import PlanStatus, from_kg, is_break_week

W, H = 720, 280
ML, MR, MT, MB = 48, 16, 18, 28
MAX_SPAN_DAYS = 3 * 365
HISTORY_BEFORE_START_DAYS = 28


def _nice_step(span: float, target_ticks: int = 5) -> float:
    raw = span / max(1, target_ticks)
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for m in (1, 2, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def _fmt(x: float) -> str:
    return f"{x:,.1f}"


def _day_label(d: date) -> str:
    return d.strftime("%a, %b ") + str(d.day) + d.strftime(", %Y")


def build_chart(status: PlanStatus) -> dict:
    plan, unit, today = status.plan, status.plan.unit, status.today
    show = lambda kg: from_kg(kg, unit)  # noqa: E731

    # ---- x range: a little history before the plan, through the projected finish
    first_weigh_in = min(status.weights) if status.weights else today
    x_start = min(today, max(first_weigh_in, plan.start_date - timedelta(days=HISTORY_BEFORE_START_DAYS)))
    x_end = max(plan.goal_date, status.path[-1].day, today + timedelta(days=28))
    x_end = min(x_end, today + timedelta(days=MAX_SPAN_DAYS))
    span_days = max(1, (x_end - x_start).days)
    x0, x1, y0, y1 = ML, W - MR, MT, H - MB

    def sx(d: date) -> float:
        return round(x0 + (d - x_start).days / span_days * (x1 - x0), 1)

    # ---- series, in display units
    trend = [(d, show(v)) for d, v in sorted(status.trend.items()) if x_start <= d <= today]
    weigh_ins = [(d, show(v)) for d, v in sorted(status.weights.items()) if x_start <= d <= today]
    projection = [(w.day, show(w.weight_kg)) for w in status.path if w.day <= x_end]
    goal = show(plan.goal_weight_kg)

    values = [v for _, v in trend + weigh_ins + projection] + [goal]
    lo, hi = min(values), max(values)
    pad = max(0.5, (hi - lo) * 0.06)
    step = _nice_step(hi - lo + 2 * pad)
    y_lo = math.floor((lo - pad) / step) * step
    y_hi = math.ceil((hi + pad) / step) * step
    # The goal label hangs below the goal line: keep ~18px of room above the axis
    while (goal - y_lo) / (y_hi - y_lo) * (H - MB - MT) < 18:
        y_lo -= step

    def sy(v: float) -> float:
        return round(y1 - (v - y_lo) / (y_hi - y_lo) * (y1 - y0), 1)

    def path(points: list[tuple[date, float]]) -> str:
        return " ".join(f"{'M' if i == 0 else 'L'}{sx(d)},{sy(v)}" for i, (d, v) in enumerate(points))

    yticks = []
    v = y_lo
    while v <= y_hi + 1e-9:
        yticks.append({"y": sy(v), "label": f"{v:,.0f}" if step >= 1 else f"{v:,.1f}"})
        v += step

    # Month ticks; every other month on long ranges
    months_every = 1 if span_days <= 240 else 2 if span_days <= 550 else 3
    xticks, m = [], date(x_start.year, x_start.month, 1)
    while m <= x_end:
        if m >= x_start and (m.month - 1) % months_every == 0:
            label = m.strftime("%b") if m.month != 1 else m.strftime("%b %Y")
            xticks.append({"x": sx(m), "label": label})
        m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)

    # Diet-break weeks, from the plan's start to the projected finish
    breaks = []
    if plan.diet_breaks:
        stop = min(x_end, status.finish_date or x_end)
        ws = sunday_before(max(x_start, plan.start_date))
        while ws <= stop:
            if is_break_week(plan, ws):
                a, b = max(ws, x_start), min(ws + timedelta(days=7), x_end)
                breaks.append({"x": sx(a), "w": round(sx(b) - sx(a), 1)})
            ws += timedelta(days=7)

    # Hover positions: each past day, then each projected week
    weigh_in_by_day = dict(weigh_ins)
    points = []
    for d, t in trend:
        rows = [{"key": "trend", "name": "Trend", "value": f"{_fmt(t)} {unit}"}]
        if d in weigh_in_by_day:
            rows.append({"key": "weigh", "name": "Weigh-in", "value": f"{_fmt(weigh_in_by_day[d])} {unit}"})
        points.append({"x": sx(d), "label": _day_label(d), "rows": rows})
    for w in status.path:
        if w.day <= today or w.day > x_end:
            continue
        name = {"break": "Diet break", "maintain": "Maintenance"}.get(w.mode, "Target")
        points.append({
            "x": sx(w.day),
            "label": "Week of " + w.day.strftime("%b ") + str(w.day.day),
            "rows": [
                {"key": "plan", "name": "Projected", "value": f"{_fmt(show(w.weight_kg))} {unit}"},
                {"key": "kcal", "name": name, "value": f"{w.kcal:,.0f} kcal"},
            ],
        })

    return {
        "w": W, "h": H, "x0": x0, "x1": x1, "y0": y0, "y1": y1,
        "yticks": yticks, "xticks": xticks, "breaks": breaks,
        "trend_path": path(trend) if len(trend) > 1 else "",
        "dots": [{"x": sx(d), "y": sy(v)} for d, v in weigh_ins],
        "proj_path": path(projection) if len(projection) > 1 else "",
        "goal_y": sy(goal), "goal_label": f"Goal {_fmt(goal)} {unit}",
        "goal_date_x": sx(plan.goal_date) if plan.goal_date <= x_end else None,
        "today_x": sx(today),
        "points": points,
    }
