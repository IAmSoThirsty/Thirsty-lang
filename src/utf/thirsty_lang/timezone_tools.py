"""Explicit time zone operations using the bundled IANA snapshot."""

import re
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
from io import BytesIO
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from utf.thirsty_lang._timezone_data import TZDB_SHA256
from utf.thirsty_lang.time_tools import (
    US_PER_DAY,
    US_PER_SECOND,
    _instant,
    parse_instant,
)

MODULE = "thirst::timezone"
FORMAT_OP = "timezone-format"
RESOLVE_OP = "timezone-resolve"
OFFSET_OP = "timezone-offset"

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_SECOND = timedelta(seconds=1)
_MAX_ARCHIVE_BYTES = 1_048_576
_ZONE_NAME = re.compile(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*")


@lru_cache(maxsize=1)
def _archive_bytes() -> bytes:
    resource = files("utf.thirsty_lang").joinpath("_tzdb.zip")
    with resource.open("rb") as stream:
        data = stream.read(_MAX_ARCHIVE_BYTES + 1)
    if len(data) > _MAX_ARCHIVE_BYTES or sha256(data).hexdigest() != TZDB_SHA256:
        raise RuntimeError("Bundled IANA time zone data failed its integrity check")
    return data


@lru_cache(maxsize=128)
def _read_zone(name: str) -> ZoneInfo:
    with ZipFile(BytesIO(_archive_bytes())) as archive:
        try:
            member = archive.getinfo(name)
        except KeyError as error:
            raise ValueError("Unknown IANA time zone") from error
        if not 44 <= member.file_size <= 65_536:
            raise RuntimeError("Invalid bundled TZif size")
        with archive.open(member) as stream:
            return ZoneInfo.from_file(stream, key=name)


def _zone(name: str) -> ZoneInfo:
    if type(name) is not str or len(name) > 128 or not _ZONE_NAME.fullmatch(name):
        raise ValueError("Expected an IANA time zone name")
    return _read_zone(name)


def _local(instant: int, name: str) -> datetime:
    utc = _EPOCH + timedelta(microseconds=_instant(instant))
    zone = _zone(name)
    try:
        return utc.astimezone(zone)
    except OverflowError as error:
        raise ValueError(
            "Local timestamp is outside years 0001 through 9999"
        ) from error


def format_local(instant: int, zone: str) -> str:
    """Render an instant with its historical local offset and exact microseconds."""
    return _local(instant, zone).isoformat(timespec="microseconds")


def offset_seconds(instant: int, zone: str) -> int:
    """Return the offset from UTC in seconds, including historical seconds."""
    offset = _local(instant, zone).utcoffset()
    assert offset is not None
    return offset // _SECOND


def resolve_local(value: str, zone: str, occurrence: str) -> int:
    """Resolve a wall time to Unix microseconds, with explicit fold selection."""
    if type(occurrence) is not str or occurrence not in ("reject", "earlier", "later"):
        raise ValueError("Expected a local time occurrence (reject, earlier, later)")
    if type(value) is not str or len(value) > 26:
        raise ValueError("Expected a local timestamp without an offset")
    try:
        wall = (_EPOCH + timedelta(microseconds=parse_instant(value + "Z"))).replace(
            tzinfo=None
        )
    except ValueError as error:
        raise ValueError("Expected a local timestamp without an offset") from error
    selected = _zone(zone)
    candidates: set[int] = set()
    try:
        for fold in (0, 1):
            utc = wall.replace(tzinfo=selected, fold=fold).astimezone(UTC)
            if utc.astimezone(selected).replace(tzinfo=None) == wall:
                delta = utc - _EPOCH
                candidates.add(
                    delta.days * US_PER_DAY
                    + delta.seconds * US_PER_SECOND
                    + delta.microseconds
                )
    except OverflowError as error:
        raise ValueError("UTC instant is outside years 0001 through 9999") from error
    if not candidates:
        raise ValueError("Local timestamp does not exist in this time zone")
    if len(candidates) != 1 and occurrence == "reject":
        raise ValueError("Ambiguous local timestamp requires earlier or later")
    return max(candidates) if occurrence == "later" else min(candidates)


def exports() -> dict:
    return {
        "format_local": format_local,
        "offset_seconds": offset_seconds,
        "resolve_local": resolve_local,
    }
