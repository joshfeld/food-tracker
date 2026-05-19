from __future__ import annotations

from datetime import date as date_cls
from datetime import timedelta

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from sqlmodel import Session, select

from app.db import get_session
from app.deps import templates, today_local
from app.models import LogEntry
from app.routers.targets import get_target_for
from app.services.nutrition import day_totals, log_entry_macros

router = APIRouter()


def _range_for(end: date_cls, span: str) -> tuple[date_cls, date_cls]:
    if span == "month":
        start = end - timedelta(days=29)
    else:
        start = end - timedelta(days=6)
    return start, end


@router.get("/history", response_class=HTMLResponse)
def show_history(
    request: Request,
    range: str = Query("week", pattern="^(week|month)$"),
    session: Session = Depends(get_session),
):
    end = today_local()
    start, end = _range_for(end, range)
    entries = list(
        session.exec(
            select(LogEntry)
            .where(LogEntry.date >= start)
            .where(LogEntry.date <= end)
            .order_by(LogEntry.date)  # type: ignore[attr-defined]
        )
    )
    by_day: dict[date_cls, list[LogEntry]] = {}
    cursor = start
    while cursor <= end:
        by_day[cursor] = []
        cursor += timedelta(days=1)
    for e in entries:
        by_day.setdefault(e.date, []).append(e)

    rows = []
    max_kcal = 0.0
    for day, day_entries in by_day.items():
        totals = day_totals(day_entries)
        target = get_target_for(session, day)
        rows.append(
            {
                "date": day,
                "totals": totals.rounded(),
                "target_kcal": target.kcal if target else None,
            }
        )
        max_kcal = max(max_kcal, totals.kcal, target.kcal if target else 0.0)

    return templates.TemplateResponse(
        "pages/history.html",
        {
            "request": request,
            "rows": rows,
            "range": range,
            "max_kcal": max_kcal or 1.0,
            "start": start,
            "end": end,
        },
    )
