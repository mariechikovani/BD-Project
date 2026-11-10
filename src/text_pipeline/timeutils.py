"""Timestamp rules.

Keep the original string, convert to UTC only when a timezone is given, and
count a record for day t if it was published in [t - 1 day, t).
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
    try:
        dt = datetime.strptime(value, MUSK_FORMAT).replace(tzinfo=UTC)
    except (TypeError, ValueError) as exc:
        raise TimestampError(f"Unsupported Musk timestamp: {value!r}") from exc
    return dict(original=value, published_at_utc=dt, precision="second",
                timezone_basis="explicit_utc_in_source")


def parse_iso_utc(value: str) -> dict:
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
    if not isinstance(value, str) or not ISO_DATE.match(value):
        raise TimestampError(f"Not a YYYY-MM-DD date: {value!r}")
    date.fromisoformat(value)
    return dict(original=value, published_at_utc=None, published_date=value,
                precision="date", timezone_basis="unknown")


def iso_z(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def period_for(dt: datetime | None, date_only: str | None = None) -> str:
    if dt is None:
        if date_only is None:
            return "unknown"
        dt = datetime.fromisoformat(date_only).replace(tzinfo=UTC)
    for name, (start, end) in PERIODS.items():
        if start <= dt < end:
            return name
    return "outside_study_period"


def daily_boundary(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    dt = dt.astimezone(UTC)
    day_start = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    return (day_start + timedelta(days=1)).date().isoformat()
