from __future__ import annotations

from calendar import monthrange
from datetime import date as date_cls
from datetime import timedelta

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from sqlmodel import Session, select

from app.db import get_session
from app.deps import templates, today_local
from app.models import LogEntry
from app.routers.targets import get_target_for
from app.services.nutrition import day_totals

router = APIRouter()

WEEKDAY_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]


def _sunday_before(d: date_cls) -> date_cls:
    # Python's weekday(): Mon=0..Sun=6. Convert so Sun=0..Sat=6, then step back.
    sun_first_idx = (d.weekday() + 1) % 7
    return d - timedelta(days=sun_first_idx)


def _saturday_after(d: date_cls) -> date_cls:
    sun_first_idx = (d.weekday() + 1) % 7
    return d + timedelta(days=(6 - sun_first_idx))


def _shift_month(d: date_cls, delta: int) -> date_cls:
    month_index = d.year * 12 + (d.month - 1) + delta
    year, m0 = divmod(month_index, 12)
    return date_cls(year, m0 + 1, 1)


@router.get("/history", response_class=HTMLResponse)
def show_history(
    request: Request,
    month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"),
    session: Session = Depends(get_session),
):
    today = today_local()
    if month:
        year, m = map(int, month.split("-"))
        try:
            month_start = date_cls(year, m, 1)
        except ValueError:
            month_start = date_cls(today.year, today.month, 1)
    else:
        month_start = date_cls(today.year, today.month, 1)

    month_end = date_cls(month_start.year, month_start.month, monthrange(month_start.year, month_start.month)[1])
    grid_start = _sunday_before(month_start)
    grid_end = _saturday_after(month_end)

    entries = list(
        session.exec(
            select(LogEntry)
            .where(LogEntry.date >= grid_start)
            .where(LogEntry.date <= grid_end)
        )
    )
    by_day: dict[date_cls, list[LogEntry]] = {}
    cursor = grid_start
    while cursor <= grid_end:
        by_day[cursor] = []
        cursor += timedelta(days=1)
    for e in entries:
        by_day[e.date].append(e)

    weeks: list[list[dict]] = []
    week: list[dict] = []
    month_kcal_total = 0.0
    days_logged = 0
    cursor = grid_start
    while cursor <= grid_end:
        totals = day_totals(by_day[cursor])
        target = get_target_for(session, cursor)
        in_month = cursor.month == month_start.month
        kcal = round(totals.kcal)
        target_kcal = round(target.kcal) if target else None
        pct = round(totals.kcal / target.kcal * 100) if target and target.kcal > 0 else None
        week.append({
            "date": cursor,
            "in_month": in_month,
            "is_today": cursor == today,
            "kcal": kcal,
            "target_kcal": target_kcal,
            "pct": pct,
        })
        if in_month:
            month_kcal_total += totals.kcal
            if kcal > 0:
                days_logged += 1
        if len(week) == 7:
            weeks.append(week)
            week = []
        cursor += timedelta(days=1)

    avg_kcal = round(month_kcal_total / days_logged) if days_logged else 0

    prev_month_d = _shift_month(month_start, -1)
    next_month_d = _shift_month(month_start, 1)

    return templates.TemplateResponse(
        "pages/history.html",
        {
            "request": request,
            "month_label": month_start.strftime("%B %Y"),
            "weeks": weeks,
            "weekday_names": WEEKDAY_NAMES,
            "prev_month": prev_month_d.strftime("%Y-%m"),
            "next_month": next_month_d.strftime("%Y-%m"),
            "this_month": today.strftime("%Y-%m"),
            "showing_current_month": month_start.year == today.year and month_start.month == today.month,
            "month_kcal_total": round(month_kcal_total),
            "avg_kcal": avg_kcal,
            "days_logged": days_logged,
        },
    )
