"""Deterministic proleptic Gregorian and fixed-offset timestamp operations."""

import re
import time
from calendar import monthrange
from datetime import UTC, date, datetime, timedelta

TIME_MODULE = "thirst::time"
CLOCK_TARGETS = {
    "clock-now": f"{TIME_MODULE}.now",
    "clock-epoch-ms": f"{TIME_MODULE}.epoch_ms",
}
US_PER_SECOND = 1_000_000
US_PER_DAY = 86400 * US_PER_SECOND
EPOCH = date(1970, 1, 1)
MIN_INSTANT = (date.min - EPOCH).days * US_PER_DAY
MAX_INSTANT = (date.max - EPOCH).days * US_PER_DAY + US_PER_DAY - 1
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIMESTAMP = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2})T"
    r"([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]{1,6}))?"
    r"(Z|[+-][0-9]{2}:[0-9]{2})"
)


def _date(text: str) -> date:
    if type(text) is not str or len(text) != 10 or not _ISO_DATE.fullmatch(text):
        raise ValueError("Expected a Gregorian date in YYYY-MM-DD form")
    return date.fromisoformat(text)


def _integer(value: int) -> int:
    if type(value) is not int:
        raise TypeError("Expected an Int time argument")
    return value


def _instant(value: int) -> int:
    value = _integer(value)
    if not MIN_INSTANT <= value <= MAX_INSTANT:
        raise ValueError("UTC instant is outside years 0001 through 9999")
    return value


def add_days(text: str, days: int) -> str:
    return date.fromordinal(_date(text).toordinal() + _integer(days)).isoformat()


def add_months(text: str, months: int) -> str:
    start = _date(text)
    index = (start.year - 1) * 12 + start.month - 1 + _integer(months)
    if not 0 <= index < 9999 * 12:
        raise ValueError("Gregorian month is outside years 0001 through 9999")
    year, month = divmod(index, 12)
    year += 1
    month += 1
    return date(year, month, min(start.day, monthrange(year, month)[1])).isoformat()


def days_between(first: str, last: str) -> int:
    return (_date(last) - _date(first)).days


def weekday(text: str) -> int:
    return _date(text).isoweekday()


def parse_instant(text: str) -> int:
    """Parse a zoned timestamp into exact Unix microseconds."""
    if type(text) is not str or len(text) > 32:
        raise ValueError("Expected a bounded UTC or fixed-offset timestamp")
    match = _TIMESTAMP.fullmatch(text)
    if match is None:
        raise ValueError("Expected a UTC or fixed-offset timestamp")
    day, hour, minute, second, fraction, offset = match.groups()
    hours, minutes, seconds = int(hour), int(minute), int(second)
    if hours >= 24 or minutes >= 60 or seconds >= 60:
        raise ValueError("Invalid timestamp time of day")
    micros = int((fraction or "").ljust(6, "0"))
    offset_seconds = 0
    if offset != "Z":
        h_offset, m_offset = int(offset[1:3]), int(offset[4:6])
        if h_offset >= 24 or m_offset >= 60:
            raise ValueError("Invalid timestamp offset")
        offset_seconds = (60 * h_offset + m_offset) * 60
        if offset[0] == "-":
            offset_seconds = -offset_seconds
    elapsed_seconds = hours * 3600 + minutes * 60 + seconds - offset_seconds
    return _instant(
        (_date(day) - EPOCH).days * US_PER_DAY
        + elapsed_seconds * US_PER_SECOND
        + micros
    )


def format_instant(micros: int) -> str:
    """Render Unix microseconds as a UTC timestamp with six fractional digits."""
    instant = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(
        microseconds=_instant(micros)
    )
    return instant.isoformat(timespec="microseconds").removesuffix("+00:00") + "Z"


def utc_date(micros: int) -> str:
    days = _instant(micros) // US_PER_DAY
    return date.fromordinal(EPOCH.toordinal() + days).isoformat()


def now() -> str:
    return datetime.now(UTC).isoformat()


def epoch_ms() -> int:
    # Preserve the existing reference contract for this live clock.
    return int(time.time() * 1000)


CALENDAR_EXPORTS = {
    "add_days": add_days,
    "add_months": add_months,
    "days_between": days_between,
    "weekday": weekday,
    "parse_instant": parse_instant,
    "format_instant": format_instant,
    "utc_date": utc_date,
}
