"""Timezone-aware datetime helpers (UTC storage, Asia/Bangkok display)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

DEFAULT_TZ_NAME = "Asia/Bangkok"


def utc_now() -> datetime:
    """Return current timezone-aware UTC datetime."""
    return datetime.now(UTC)


def to_local(dt: datetime | None, tz_name: str = DEFAULT_TZ_NAME) -> datetime | None:
    """Convert a datetime (assuming UTC if naive) to target timezone."""
    if dt is None:
        return None
    tz = ZoneInfo(tz_name)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(tz)


def format_local(
    dt: datetime | None,
    tz_name: str = DEFAULT_TZ_NAME,
    fmt: str = "%Y-%m-%d %H:%M %Z",
) -> str:
    """Format a datetime in the configured display timezone."""
    if dt is None:
        return "N/A"
    local_dt = to_local(dt, tz_name)
    assert local_dt is not None
    return local_dt.strftime(fmt)


def local_today(tz_name: str = DEFAULT_TZ_NAME) -> date:
    """Return today's date in the display timezone."""
    return datetime.now(ZoneInfo(tz_name)).date()


def comparison_windows(
    end_date: date,
    days: int,
) -> tuple[tuple[date, date], tuple[date, date]]:
    """Return equal-length (current_start, current_end) and (prev_start, prev_end) date windows."""
    if days < 1:
        raise ValueError("days must be >= 1")
    current_start = end_date - timedelta(days=days - 1)
    prev_end = current_start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)
    return (current_start, end_date), (prev_start, prev_end)
