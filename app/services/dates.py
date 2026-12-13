"""Calendar helpers. Weeks run Sunday to Saturday throughout the app."""
from __future__ import annotations

from datetime import date, timedelta


def sunday_before(d: date) -> date:
    """The Sunday that starts d's week (d itself if it is a Sunday)."""
    # Python's weekday(): Mon=0..Sun=6. Convert so Sun=0..Sat=6, then step back.
    return d - timedelta(days=(d.weekday() + 1) % 7)


def saturday_after(d: date) -> date:
    """The Saturday that ends d's week (d itself if it is a Saturday)."""
    return d + timedelta(days=6 - (d.weekday() + 1) % 7)
