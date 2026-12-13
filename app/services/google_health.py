"""Mirror diary entries to Google Health as nutrition logs.

Uses the Google Health API v4 (which replaced the Fitbit Web API):
  POST {API_BASE}/users/me/dataTypes/nutrition-log/dataPoints             create
  POST {API_BASE}/users/me/dataTypes/nutrition-log/dataPoints:batchDelete delete

Logs are written as "anonymous food" (name + macros), which Google does not
allow to be updated, so an edit here is a delete followed by a create.

Every sync function opens its own DB session, because they run as FastAPI
background tasks after the request's session has closed.
"""
from __future__ import annotations

import logging
import random
import threading
import time as time_mod
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.orm.exc import StaleDataError
from sqlmodel import Session, select

from app import db as app_db
from app.config import Settings, get_settings
from app.models import GoogleAuth, GooglePendingDelete, GoogleSync, LogEntry, LogKind, MealType
from app.services.nutrition import log_entry_macros, omitted_names

log = logging.getLogger(__name__)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API_BASE = "https://health.googleapis.com/v4"
NUTRITION_LOGS = f"{API_BASE}/users/me/dataTypes/nutrition-log/dataPoints"
SCOPE = "https://www.googleapis.com/auth/googlehealth.nutrition.writeonly"

# Backdated entries have no time of day; use a typical time for the meal.
MEAL_DEFAULT_TIMES = {
    MealType.breakfast: time(8, 0),
    MealType.lunch: time(12, 30),
    MealType.snack: time(15, 0),
    MealType.dinner: time(18, 30),
}
MEAL_TYPES = {
    MealType.breakfast: "BREAKFAST",
    MealType.lunch: "LUNCH",
    MealType.dinner: "DINNER",
    MealType.snack: "SNACK",
}
LOG_DURATION = timedelta(minutes=15)
RETRY_STATUSES = {429, 503, 504}
RETRY_DELAYS = (0.5, 1.5, 4.0)

# Serialize all remote work: two quick edits to the same entry must not race
# into two remote logs. Single-user app, so a global lock is fine.
_sync_lock = threading.Lock()


class GoogleHealthError(Exception):
    pass


class NeedsReconnect(GoogleHealthError):
    """The stored refresh token no longer works; the user must reconnect."""


class _EntryGone(Exception):
    """The entry was deleted locally while we were uploading it."""


# ---------------------------------------------------------------- status


class Status:
    off = "off"  # no client ID/secret configured
    disconnected = "disconnected"
    needs_reconnect = "needs_reconnect"
    connected = "connected"


def get_auth(session: Session) -> GoogleAuth | None:
    return session.exec(select(GoogleAuth)).first()


def get_status(session: Session, settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    if not settings.google_enabled:
        return Status.off
    auth = get_auth(session)
    if auth is None:
        return Status.disconnected
    if auth.needs_reconnect:
        return Status.needs_reconnect
    return Status.connected


# ---------------------------------------------------------------- payload


def _as_utc(dt: datetime) -> datetime:
    """SQLite hands datetimes back naive; they were stored as UTC."""
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _rfc3339(dt: datetime) -> str:
    return _as_utc(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc_offset(dt: datetime) -> str:
    offset = dt.utcoffset() or timedelta(0)
    return f"{int(offset.total_seconds())}s"


def entry_start_time(entry: LogEntry, tz_name: str) -> datetime:
    """When the food was eaten, as an aware local datetime.

    If the entry was logged on the day it's for, use the moment it was logged.
    Otherwise (backdated or logged ahead) use the meal's default time.
    """
    tz = ZoneInfo(tz_name)
    if entry.created_at is not None:
        created_local = _as_utc(entry.created_at).astimezone(tz)
        if created_local.date() == entry.date:
            return created_local.replace(microsecond=0)
    return datetime.combine(entry.date, MEAL_DEFAULT_TIMES[entry.meal_type], tzinfo=tz)


def display_name(entry: LogEntry) -> str:
    if entry.kind == LogKind.food and entry.food is not None:
        name = entry.food.name
        if entry.food.brand:
            name = f"{name} ({entry.food.brand})"
    elif entry.kind == LogKind.recipe and entry.recipe is not None:
        name = entry.recipe.name
        left_out = omitted_names(entry)
        if left_out:
            name = f"{name} (without {', '.join(left_out)})"
    else:
        name = "Food"
    if entry.quantity != 1:
        name = f"{name} ({entry.quantity:g} servings)"
    return name


def _r(x: float) -> float:
    return round(max(x, 0.0), 2)


def build_nutrition_log(entry: LogEntry, tz_name: str) -> dict[str, Any]:
    """The request body for creating one anonymous-food nutrition log."""
    macros = log_entry_macros(entry)
    start = entry_start_time(entry, tz_name)
    end = start + LOG_DURATION
    return {
        "nutritionLog": {
            "interval": {
                "startTime": _rfc3339(start),
                "startUtcOffset": _utc_offset(start),
                "endTime": _rfc3339(end),
                "endUtcOffset": _utc_offset(end),
            },
            "foodDisplayName": display_name(entry),
            "mealType": MEAL_TYPES[entry.meal_type],
            "energy": {"kcal": _r(macros.kcal)},
            "energyFromFat": {"kcal": _r(macros.fat * 9)},
            "totalFat": {"grams": _r(macros.fat)},
            "totalCarbohydrate": {"grams": _r(macros.carbs)},
            "nutrients": [
                {"nutrient": "PROTEIN", "quantity": {"grams": _r(macros.protein)}},
                {"nutrient": "SUGAR", "quantity": {"grams": _r(macros.sugar)}},
            ],
        }
    }


# ---------------------------------------------------------------- OAuth


def auth_url(settings: Settings, state: str) -> str:
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",  # always return a refresh token
        "include_granted_scopes": "false",
        "state": state,
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def _error_text(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return f"HTTP {resp.status_code}: {resp.text[:200]}"
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        msg = err.get("message") or err.get("status") or ""
        return f"HTTP {resp.status_code}: {msg}"[:500]
    if isinstance(err, str):
        desc = body.get("error_description", "")
        return f"{err}: {desc}" if desc else err
    return f"HTTP {resp.status_code}"


def exchange_code(session: Session, settings: Settings, code: str, http: httpx.Client | None = None) -> GoogleAuth:
    """Trade the OAuth callback code for tokens and store them (replacing any old account)."""
    client = http or httpx.Client(timeout=20)
    try:
        resp = client.post(
            TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
            },
        )
    finally:
        if http is None:
            client.close()
    if resp.status_code != 200:
        raise GoogleHealthError(f"Google sign-in failed ({_error_text(resp)})")
    data = resp.json()
    granted = set((data.get("scope") or "").split())
    if SCOPE not in granted:
        raise GoogleHealthError(
            "Google Health nutrition access wasn't granted. Connect again and leave the nutrition box checked."
        )
    refresh_token = data.get("refresh_token")
    if not refresh_token:
        raise GoogleHealthError("Google didn't return a refresh token. Try connecting again.")

    for old in session.exec(select(GoogleAuth)).all():
        session.delete(old)
    auth = GoogleAuth(
        refresh_token=refresh_token,
        access_token=data.get("access_token"),
        access_expires_at=datetime.now(timezone.utc) + timedelta(seconds=int(data.get("expires_in", 3600))),
    )
    session.add(auth)
    session.commit()
    session.refresh(auth)
    return auth


def revoke(token: str) -> None:
    try:
        httpx.post(REVOKE_URL, data={"token": token}, timeout=10)
    except httpx.HTTPError:
        log.warning("Google token revoke failed; continuing with disconnect")


# ---------------------------------------------------------------- API client


class GoogleHealthClient:
    """Authorized calls to the Google Health API, refreshing the token as needed."""

    def __init__(self, session: Session, settings: Settings | None = None, http: httpx.Client | None = None):
        self.session = session
        self.settings = settings or get_settings()
        self.http = http or httpx.Client(timeout=20)
        self._owns_http = http is None

    def close(self) -> None:
        if self._owns_http:
            self.http.close()

    def __enter__(self) -> "GoogleHealthClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def _auth(self) -> GoogleAuth:
        auth = get_auth(self.session)
        if auth is None or auth.needs_reconnect:
            raise NeedsReconnect("Google Health isn't connected")
        return auth

    def _refresh(self, auth: GoogleAuth) -> str:
        resp = self.http.post(
            TOKEN_URL,
            data={
                "client_id": self.settings.google_client_id,
                "client_secret": self.settings.google_client_secret,
                "refresh_token": auth.refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if resp.status_code != 200:
            text = _error_text(resp)
            if resp.status_code in (400, 401) and "invalid_grant" in text:
                # Expired (Testing-mode tokens last ~7 days) or revoked.
                auth.needs_reconnect = True
                self.session.add(auth)
                self.session.commit()
                raise NeedsReconnect("Google Health needs to be reconnected")
            raise GoogleHealthError(f"Token refresh failed ({text})")
        data = resp.json()
        auth.access_token = data["access_token"]
        auth.access_expires_at = datetime.now(timezone.utc) + timedelta(seconds=int(data.get("expires_in", 3600)))
        self.session.add(auth)
        self.session.commit()
        return auth.access_token

    def _token(self, force_refresh: bool = False) -> str:
        auth = self._auth()
        fresh = (
            auth.access_token
            and auth.access_expires_at
            and _as_utc(auth.access_expires_at) > datetime.now(timezone.utc) + timedelta(seconds=60)
        )
        if fresh and not force_refresh:
            return auth.access_token  # type: ignore[return-value]
        return self._refresh(auth)

    def _post(self, url: str, body: dict[str, Any]) -> httpx.Response:
        token = self._token()
        refreshed = False
        attempt = 0
        while True:
            try:
                resp = self.http.post(url, json=body, headers={"Authorization": f"Bearer {token}"})
            except httpx.HTTPError as exc:
                if attempt < len(RETRY_DELAYS):
                    _backoff(attempt)
                    attempt += 1
                    continue
                raise GoogleHealthError(f"Couldn't reach Google Health ({exc.__class__.__name__})") from exc
            if resp.status_code == 401 and not refreshed:
                token = self._token(force_refresh=True)
                refreshed = True
                continue
            if resp.status_code in RETRY_STATUSES and attempt < len(RETRY_DELAYS):
                _backoff(attempt)
                attempt += 1
                continue
            return resp

    def create_log(self, body: dict[str, Any]) -> str:
        resp = self._post(NUTRITION_LOGS, body)
        if resp.status_code >= 300:
            raise GoogleHealthError(_error_text(resp))
        name = _created_name(resp.json())
        if not name:
            raise GoogleHealthError(f"Unexpected response from Google Health: {resp.text[:200]}")
        return name

    def delete_logs(self, names: list[str]) -> None:
        if not names:
            return
        resp = self._post(f"{NUTRITION_LOGS}:batchDelete", {"names": names})
        if resp.status_code == 404:
            return  # already gone
        if resp.status_code >= 300:
            raise GoogleHealthError(_error_text(resp))


def _created_name(data: dict[str, Any]) -> str | None:
    """Pull the new data point's name out of a create response.

    The API answers with an operation, `{"done": true, "response": {"name": ...}}`;
    accept a bare data point too.
    """
    inner = data.get("response")
    if isinstance(inner, dict) and isinstance(inner.get("name"), str):
        return inner["name"]
    name = data.get("name")
    if isinstance(name, str) and "/dataPoints/" in name:
        return name
    return None


def _backoff(attempt: int) -> None:
    time_mod.sleep(RETRY_DELAYS[attempt] * (0.75 + random.random() / 2))


# ---------------------------------------------------------------- hooks used by routes


def mark_for_sync(session: Session, entry: LogEntry) -> bool:
    """Flag an added or edited entry for upload. Returns True if it should be
    synced right away (i.e. we're connected). Caller commits."""
    status = get_status(session)
    if status == Status.off:
        return False
    if status == Status.disconnected and not entry.google_name:
        return False
    entry.google_sync = GoogleSync.pending.value
    entry.google_error = None
    session.add(entry)
    return status == Status.connected


def forget_entry(session: Session, entry: LogEntry) -> str | None:
    """Call before deleting an entry. Returns the remote name to delete now, or
    queues it for later if we can't reach Google at the moment. Caller commits."""
    name = entry.google_name
    status = get_status(session)
    if not name or status == Status.off:
        return None
    if status == Status.connected:
        return name
    _queue_delete(session, name, "Waiting for Google Health connection")
    return None


def _queue_delete(session: Session, name: str, error: str | None) -> None:
    existing = session.exec(select(GooglePendingDelete).where(GooglePendingDelete.name == name)).first()
    row = existing or GooglePendingDelete(name=name)
    row.last_error = (error or "")[:500] or None
    session.add(row)


def pending_count(session: Session) -> int:
    entries = session.exec(
        select(LogEntry).where(LogEntry.google_sync.in_([GoogleSync.pending.value, GoogleSync.failed.value]))  # type: ignore[union-attr]
    ).all()
    deletes = session.exec(select(GooglePendingDelete)).all()
    return len(entries) + len(deletes)


# ---------------------------------------------------------------- background sync


def _sync_one(session: Session, client: GoogleHealthClient, entry: LogEntry) -> None:
    """Replace the entry's remote log with a fresh one. Raises NeedsReconnect."""
    settings = client.settings
    if entry.google_name:
        try:
            client.delete_logs([entry.google_name])
        except NeedsReconnect:
            raise
        except GoogleHealthError as exc:
            _queue_delete(session, entry.google_name, str(exc))
        entry.google_name = None
        session.add(entry)
        session.commit()
    try:
        name = client.create_log(build_nutrition_log(entry, settings.tz))
    except NeedsReconnect:
        raise
    except GoogleHealthError as exc:
        entry.google_sync = GoogleSync.failed.value
        entry.google_error = str(exc)[:500]
        session.add(entry)
        session.commit()
        return
    entry.google_name = name
    entry.google_sync = GoogleSync.synced.value
    entry.google_error = None
    session.add(entry)
    try:
        session.commit()
    except StaleDataError:
        # Deleted here mid-upload: take the new remote log back out.
        session.rollback()
        _delete_or_queue(session, client, name)
        raise _EntryGone from None


def _delete_or_queue(session: Session, client: GoogleHealthClient, name: str) -> None:
    try:
        client.delete_logs([name])
    except GoogleHealthError as exc:
        _queue_delete(session, name, str(exc))
        session.commit()


def _still_exists(entry_id: int) -> bool:
    with Session(app_db.engine) as check:
        return check.get(LogEntry, entry_id) is not None


def sync_entries(entry_ids: list[int]) -> None:
    with _sync_lock, Session(app_db.engine) as session:
        if get_status(session) != Status.connected:
            return
        with GoogleHealthClient(session) as client:
            for entry_id in entry_ids:
                entry = session.get(LogEntry, entry_id)
                if entry is None:
                    continue
                try:
                    _sync_one(session, client, entry)
                except NeedsReconnect:
                    return  # entries stay pending until reconnect
                except _EntryGone:
                    continue
                except Exception as exc:  # never let a background task die silently mid-batch
                    log.exception("Google Health sync failed for entry %s", entry_id)
                    session.rollback()
                    entry = session.get(LogEntry, entry_id)
                    if entry is not None:
                        entry.google_sync = GoogleSync.failed.value
                        entry.google_error = f"Unexpected error: {exc}"[:500]
                        session.add(entry)
                        session.commit()
                    continue
                # If the entry was deleted while we were uploading it, take the
                # new remote log back out so it isn't orphaned.
                if entry.google_name and not _still_exists(entry_id):
                    name = entry.google_name
                    session.expunge(entry)
                    _delete_or_queue(session, client, name)


def sync_entry(entry_id: int) -> None:
    sync_entries([entry_id])


def delete_remote(name: str) -> None:
    with _sync_lock, Session(app_db.engine) as session:
        try:
            with GoogleHealthClient(session) as client:
                client.delete_logs([name])
        except GoogleHealthError as exc:
            _queue_delete(session, name, str(exc))
            session.commit()


def _retry_deletes(session: Session, client: GoogleHealthClient) -> None:
    for row in session.exec(select(GooglePendingDelete)).all():
        try:
            client.delete_logs([row.name])
        except NeedsReconnect:
            raise
        except GoogleHealthError as exc:
            row.last_error = str(exc)[:500]
            session.add(row)
            session.commit()
            continue
        session.delete(row)
        session.commit()


def retry_all() -> None:
    """Flush queued deletes, then upload every pending or failed entry."""
    with _sync_lock, Session(app_db.engine) as session:
        if get_status(session) != Status.connected:
            return
        with GoogleHealthClient(session) as client:
            try:
                _retry_deletes(session, client)
            except NeedsReconnect:
                return
    ids = _ids_where(
        LogEntry.google_sync.in_([GoogleSync.pending.value, GoogleSync.failed.value])  # type: ignore[union-attr]
    )
    sync_entries(ids)


def _ids_where(*conditions: Any) -> list[int]:
    with Session(app_db.engine) as session:
        stmt = select(LogEntry.id).where(*conditions).order_by(LogEntry.date, LogEntry.created_at)
        return [i for i in session.exec(stmt).all() if i is not None]


def mark_day(session: Session, day: date) -> list[int]:
    """Flag every entry on a day for (re-)upload. Caller commits."""
    entries = session.exec(select(LogEntry).where(LogEntry.date == day)).all()
    for e in entries:
        e.google_sync = GoogleSync.pending.value
        e.google_error = None
        session.add(e)
    return [e.id for e in entries if e.id is not None]
