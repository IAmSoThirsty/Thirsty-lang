"""Installed host parity for explicit IANA time zone conversion."""

import io
import json
import shutil
from zipfile import ZipFile

import pytest

from tests.test_portable_text import launch, write
from utf.thirsty_lang import js_policy
from utf.thirsty_lang import timezone_tools as zones
from utf.thirsty_lang._timezone_data import TZDB_SHA256, TZDB_VERSION, TZDB_ZONE_COUNT
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED
from utf.thirsty_lang.time_tools import MIN_INSTANT, parse_instant

ALLOW_IMPORT = 'when action == "import" and target == "thirst::timezone" => ALLOW\n'
ALLOW_OUTPUT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"


def test_snapshot_and_historical_offsets(monkeypatch):
    monkeypatch.setenv("TZ", "Pacific/Apia")
    monkeypatch.setenv("PYTHONTZPATH", "/unavailable")
    assert TZDB_VERSION == "2026f"
    assert zones.format_local(0, "US/Eastern") == "1969-12-31T19:00:00.000000-05:00"
    paris = parse_instant("1900-01-01T00:00:00Z")
    assert zones.offset_seconds(paris, "Europe/Paris") == 561
    assert (
        zones.format_local(paris, "Europe/Paris")
        == "1900-01-01T00:09:21.000000+00:09:21"
    )
    cuba = parse_instant("2026-11-03T12:00:00Z")
    assert (
        zones.format_local(cuba, "America/Havana") == "2026-11-03T08:00:00.000000-04:00"
    )


def test_entire_bundled_database_is_loadable():
    with ZipFile(io.BytesIO(zones._archive_bytes())) as archive:
        keys = archive.namelist()
    assert len(keys) == len(set(keys)) == TZDB_ZONE_COUNT == 598
    for name in keys:
        offset = zones.offset_seconds(0, name)
        assert -86400 < offset < 86400, name


@pytest.mark.parametrize(
    ("name", "wall", "earlier", "later"),
    [
        (
            "America/New_York",
            "2024-11-03T01:30:00.123456",
            "2024-11-03T05:30:00.123456Z",
            "2024-11-03T06:30:00.123456Z",
        ),
        (
            "Australia/Lord_Howe",
            "2024-04-07T01:45:00",
            "2024-04-06T14:45:00Z",
            "2024-04-06T15:15:00Z",
        ),
    ],
)
def test_repeated_local_times_require_an_explicit_occurrence(
    name, wall, earlier, later
):
    with pytest.raises(ValueError, match="Ambiguous"):
        zones.resolve_local(wall, name, "reject")
    assert zones.resolve_local(wall, name, "earlier") == parse_instant(earlier)
    assert zones.resolve_local(wall, name, "later") == parse_instant(later)


@pytest.mark.parametrize(
    ("name", "wall"),
    [
        ("America/New_York", "2024-03-10T02:30:00"),
        ("Australia/Lord_Howe", "2024-10-06T02:15:00"),
        ("Pacific/Apia", "2011-12-30T12:00:00"),
    ],
)
def test_skipped_local_times_are_rejected(name, wall):
    for occurrence in ("reject", "earlier", "later"):
        with pytest.raises(ValueError, match="does not exist"):
            zones.resolve_local(wall, name, occurrence)


def test_local_time_input_and_range_validation():
    for name in ("../UTC", "/UTC", "Europe//Paris", "America\\New_York", "Not/A_Zone"):
        with pytest.raises(ValueError, match="IANA time zone"):
            zones.offset_seconds(0, name)
    with pytest.raises(TypeError, match="Int"):
        zones.format_local(True, "UTC")
    with pytest.raises(ValueError, match="years"):
        zones.format_local(MIN_INSTANT, "America/New_York")
    with pytest.raises(ValueError, match="years"):
        zones.resolve_local("0001-01-01T00:00:00", "Etc/GMT-14", "reject")
    for value in (
        "2024-03-10T03:30:00Z",
        "2024-03-10T03:30:00+05:00",
        "2024-02-30T03:30:00",
    ):
        with pytest.raises(ValueError, match="local timestamp"):
            zones.resolve_local(value, "Etc/UTC", "reject")
    with pytest.raises(ValueError, match="occurrence"):
        zones.resolve_local("2024-03-10T03:30:00", "Etc/UTC", "guess")


def test_private_protocol_checks_snapshot_and_import_binding():
    request = {
        "op": "timezone-resolve",
        "authority": "reader",
        "policy": ALLOW_IMPORT + DENY,
        "value": "2500-01-01T00:00:00.123456",
        "zone": "Etc/UTC",
        "occurrence": "reject",
        "tzdb_version": TZDB_VERSION,
        "tzdb_sha256": TZDB_SHA256,
        "effects": [],
    }

    def exchange(envelope):
        output, error = io.BytesIO(), io.StringIO()
        code = js_policy._serve(
            io.BytesIO(json.dumps(envelope).encode()), output, error, private_json=True
        )
        return code, output.getvalue(), error.getvalue()

    assert exchange(request) == (0, b'"16725225600123456"', "")
    status, output, error = exchange({**request, "tzdb_sha256": "0" * 64})
    assert (status, output) == (1, b"")
    assert "Incompatible bundled IANA time zone data" in error
    status, output, error = exchange({**request, "policy": DENY})
    assert (status, output) == (2, b"")
    assert "thirst::timezone" in error
    assert exchange({**request, "zone": "Not/A_Zone"})[:2] == (
        GUEST_OPERATION_FAILED,
        b"",
    )


def test_named_time_zones_on_both_hosts(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node required for portable time zone conformance")
    source = write(
        tmp_path / "entry.thirsty",
        'import "thirst::timezone" as zone\n'
        "glass local(instant: Int) -> String effects [] {\n"
        '    return zone.format_local(instant, "Etc/UTC")\n'
        "}\n"
        "pour local(16725225600123456)\n"
        'pour zone.resolve_local("2500-01-01T00:00:00.123456", "Etc/UTC", "reject")\n'
        'pour zone.offset_seconds(0, "America/New_York")\n'
        'spillage { zone.resolve_local("2024-03-10T02:30:00", "America/New_York", "later") }\n'
        'error { pour "nonexistent" }\n',
    )
    for allowed in (True, False):
        policy = write(
            tmp_path / "policy.tarl",
            (ALLOW_IMPORT if allowed else "") + ALLOW_OUTPUT + DENY,
        )
        launch(tmp_path, "build", source, "--policy", policy)
        for host, entry in (("run", source), ("run-js", source.with_suffix(".js"))):
            launch(
                tmp_path,
                host,
                entry,
                "--policy",
                policy,
                "--authority",
                "reader",
                code=0 if allowed else 2,
                output=(
                    "2500-01-01T00:00:00.123456+00:00\n16725225600123456\n-18000\nnonexistent\n"
                    if allowed
                    else ""
                ),
                error=None if allowed else "thirst::timezone",
            )
