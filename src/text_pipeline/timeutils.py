"""Timestamp parsing and daily-boundary rules.

Rules (agreed with Jade):
- Keep the original timestamp string exactly as the source gave it.
- Only convert to UTC when the source states the timezone.
- Never invent a time of day or timezone for date-only values.
- Daily boundary t is 00:00 UTC. A record belongs to boundary t when it was
  published in the half-open interval [t - 1 day, t). A record stamped exactly
  at t therefore belongs to t + 1 day, not t.
"""
import re
from datetime import date, datetime, timedelta, timezone

from .config import PERIODS

UTC = timezone.utc
MUSK_FORMAT = "%a %b %d %H:%M:%S UTC %Y"
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class TimestampError(ValueError):
    pass


def parse_musk(value: str) -> dict:
    """Musk archive: 'Fri Jun 04 18:31:57 UTC 2010' (explicit UTC, seconds)."""
    try:
        dt = datetime.strptime(value, MUSK_FORMAT).replace(tzinfo=UTC)
    except (TypeError, ValueError) as exc:
        raise TimestampError(f"Unsupported Musk timestamp: {value!r}") from exc
    return dict(original=value, published_at_utc=dt, precision="second",
                timezone_basis="explicit_utc_in_source")


def parse_iso_utc(value: str) -> dict:
    """ISO-8601 with an explicit offset or 'Z', e.g. '2023-02-22T00:30:23.797Z'."""
    if not isinstance(value, str) or ISO_DATE.match(value):
        raise TimestampError(f"Not a full ISO timestamp: {value!r}")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise TimestampError(f"Unsupported ISO timestamp: {value!r}") from exc
    if dt.tzinfo is None:
        raise TimestampError(f"Timestamp has no timezone: {value!r}")
    frac = re.search(r"T\d{2}:\d{2}:\d{2}(\.\d+)?", value)
    if frac is None:
        precision = "minute"
    elif frac.group(1):
        precision = "millisecond" if len(frac.group(1)) <= 4 else "microsecond"
    else:
        precision = "second"
    return dict(original=value, published_at_utc=dt.astimezone(UTC), precision=precision,
                timezone_basis="explicit_offset_in_source")


def parse_date_only(value: str) -> dict:
    """Date without a time or timezone. No UTC instant is derived."""
    if not isinstance(value, str) or not ISO_DATE.match(value):
        raise TimestampError(f"Not a YYYY-MM-DD date: {value!r}")
    date.fromisoformat(value)  # validates the calendar date
    return dict(original=value, published_at_utc=None, published_date=value,
                precision="date", timezone_basis="unknown")


def iso_z(dt: datetime | None) -> str | None:
    """UTC datetime -> '2023-02-22T00:30:23.797000Z' (stable string form)."""
    if dt is None:
        return None
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def period_for(dt: datetime | None, date_only: str | None = None) -> str:
    """Name of the study period, or 'outside_study_period'.

    Date-only values are placed by calendar date. That is a storage label only;
    it does not make them eligible for timestamp-dependent features.
    """
    if dt is None:
        if date_only is None:
            return "unknown"
        dt = datetime.fromisoformat(date_only).replace(tzinfo=UTC)
    for name, (start, end) in PERIODS.items():
        if start <= dt < end:
            return name
    return "outside_study_period"


def daily_boundary(dt: datetime | None) -> str | None:
    """Return boundary date t (YYYY-MM-DD) such that dt is in [t - 1 day, t)."""
    if dt is None:
        return None
    dt = dt.astimezone(UTC)
    day_start = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    return (day_start + timedelta(days=1)).date().isoformat()
