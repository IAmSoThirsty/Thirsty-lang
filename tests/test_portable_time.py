"""Portable calendar arithmetic and exact policy for clock reads."""

import json
import random
import shutil
from datetime import UTC, datetime, timedelta, timezone

import pytest

from utf.thirsty_lang import js_policy, time_tools

from .test_governed_js_host import run_node_probe
from .test_js_policy import envelope, exchange
from .test_js_source_modules import launch, write

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
UTC_CASES = (
    ("0001-01-01T00:00:00Z", "0001-01-01T00:00:00.000000Z"),
    ("0099-02-03T00:01:00.1+00:01", "0099-02-03T00:00:00.100000Z"),
    ("1969-12-31T23:59:59.999999Z", "1969-12-31T23:59:59.999999Z"),
    ("2000-03-01T00:15:00.123456+01:30", "2000-02-29T22:45:00.123456Z"),
    ("2024-01-01T23:59:00-00:30", "2024-01-02T00:29:00.000000Z"),
    ("9999-12-31T23:59:59.999999Z", "9999-12-31T23:59:59.999999Z"),
)
INVALID = (
    "0000-01-01T00:00:00Z",
    "0001-01-01T00:00:00+00:01",
    "9999-12-31T23:59:59-00:01",
    "1900-02-29T00:00:00Z",
    "2024-02-30T00:00:00Z",
    "2024-01-01T24:00:00Z",
    "2024-01-01T23:00:60Z",
    "2024-01-01T00:00:00+24:00",
    "2024-01-01T00:00:00+01:60",
    "2024-01-01T00:00:00.1234567Z",
    "2024-01-01T00:00:00",
    "2024-01-01t00:00:00z",
    "2024-01-01T00:00:00Z\n",
)


def timeline_cases():
    for raw, canonical in UTC_CASES:
        iso = datetime.fromisoformat(canonical)
        delta = iso - EPOCH
        yield raw, str(delta // timedelta(microseconds=1)), canonical
    randomizer = random.Random(420026)
    for _ in range(350):
        micros = randomizer.randrange(-50_000_000_000_000_000, 210_000_000_000_000_000)
        date = EPOCH + timedelta(microseconds=micros)
        offset = timezone(timedelta(minutes=randomizer.randrange(-1439, 1440)))
        raw = date.astimezone(offset).isoformat(timespec="microseconds")
        canonical = date.isoformat(timespec="microseconds").removesuffix("+00:00") + "Z"
        yield raw, str(micros), canonical


def test_offsets_and_negative_epochs_match_independent_datetime_oracle(tmp_path):
    values = list(timeline_cases())
    for raw, micros, canonical in values:
        assert time_tools.parse_instant(raw) == int(micros)
        assert time_tools.format_instant(int(micros)) == canonical
        assert time_tools.utc_date(int(micros)) == canonical[:10]
    run_node_probe(
        tmp_path,
        "const values = "
        + json.dumps(values)
        + ";\nconst invalid = "
        + json.dumps(INVALID)
        + ";\n"
        + r"""
const assert = require('node:assert/strict');
const time = __timeModule();
for (const [raw, micros, canonical] of values) {
  const parsed = time.get('parse_instant')(raw);
  assert.equal(parsed, BigInt(micros), raw);
  assert.equal(time.get('format_instant')(parsed), canonical);
  assert.equal(time.get('utc_date')(parsed), canonical.slice(0, 10));
}
for (const raw of invalid) assert.throws(() => time.get('parse_instant')(raw));
assert.equal(time.get('add_months')('2024-01-31', 1n), '2024-02-29');
assert.equal(time.get('add_months')('2023-03-31', -1n), '2023-02-28');
assert.equal(time.get('add_months')('0001-01-31', 1n), '0001-02-28');
assert.equal(time.get('add_months')('9999-11-30', 1n), '9999-12-30');
assert.equal(time.get('add_days')('2000-01-01', -1n), '1999-12-31');
assert.equal(time.get('days_between')('1600-01-01', '2000-01-01'), 146097n);
assert.equal(time.get('weekday')('0001-01-01'), 1n);
assert.equal(time.get('weekday')('2024-02-25'), 7n);
assert.throws(() => time.get('add_days')('9999-12-31', 1n));
assert.throws(() => time.get('add_months')('0001-01-01', -1n));
assert.throws(() => time.get('add_months')('2024-01-01', true));
assert.throws(() => time.get('format_instant')(true));
""",
    )


@pytest.mark.parametrize("text", INVALID)
def test_invalid_timestamp_refused(text):
    with pytest.raises(ValueError):
        time_tools.parse_instant(text)


def test_date_arithmetic_boundaries():
    assert time_tools.add_months("2024-01-31", 1) == "2024-02-29"
    assert time_tools.add_months("2023-03-31", -1) == "2023-02-28"
    assert time_tools.add_days("2000-01-01", -1) == "1999-12-31"
    assert time_tools.weekday("0001-01-01") == 1
    assert time_tools.weekday("2024-02-25") == 7
    assert time_tools.days_between("1600-01-01", "2000-01-01") == 146097
    assert time_tools.days_between("2000-01-01", "1600-01-01") == -146097
    with pytest.raises(ValueError):
        time_tools.add_months("0001-01-01", -1)
    with pytest.raises(ValueError):
        time_tools.add_days("9999-12-31", 1)
    with pytest.raises(TypeError):
        time_tools.add_days("2024-01-01", True)
    with pytest.raises(TypeError):
        time_tools.format_instant(True)


@pytest.mark.parametrize(
    ("op", "hook", "sample", "reply"),
    [
        (
            "clock-now",
            "now",
            "2000-01-01T01:02:03.456789+00:00",
            "2000-01-01T01:02:03.456789+00:00",
        ),
        ("clock-epoch-ms", "epoch_ms", -1, "-1"),
    ],
)
def test_clock_requires_import_and_exact_read_before_sampling(
    monkeypatch, op, hook, sample, reply
):
    calls = []

    def observe():
        calls.append(hook)
        return sample

    monkeypatch.setattr(js_policy, hook, observe)
    allow_import = 'when action == "import" and target == "thirst::time" => ALLOW\n'
    allow_read = f'when action == "read" and target == "thirst::time.{hook}" => ALLOW\n'
    deny = "when true => DENY"
    for policy in (allow_import, allow_read):
        code, payload, _ = exchange(envelope(policy + deny, op), private_json=True)
        assert (code, payload, calls) == (2, b"", [])
    request = envelope(allow_import + allow_read + deny, op)
    assert exchange(dict(request, value="other"), private_json=True)[:2] == (1, b"")
    assert exchange(request)[:2] == (1, b"")
    assert not calls
    code, payload, error = exchange(request, private_json=True)
    assert (code, json.loads(payload), error, calls) == (0, reply, "", [hook])


def test_pure_calendar_keeps_clock_effects_out_of_reexports(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node required for cross-host time verification")
    helper = write(
        tmp_path / "schedule.thirsty",
        'module schedule: pure\nimport "thirst::time" as t\n'
        "drink current = t.now\n"
        "glass due(text: String) -> String { return t.add_months(text, 1) }\n"
        "glass stamp(text: String) -> String { return t.format_instant(t.parse_instant(text)) }\n",
    )
    entry = write(
        tmp_path / "timeline.thirsty",
        'import "schedule.thirsty" as s\n'
        'pour s.due("2024-01-31")\n'
        'pour s.stamp("2000-03-01T00:15:00.123456+01:30")\n'
        'spillage { s.current() } error { pour "clock refused" }\n',
    )
    policy = write(
        tmp_path / "policy.tarl",
        'when action == "import" and target in ["thirst::time", '
        + json.dumps(str(helper.resolve()))
        + "] => ALLOW\n"
        'when action == "read" and target == "thirst::time.now" => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
        "when true => DENY\n",
    )
    launch(tmp_path, "build", entry, "--policy", policy)
    for host, program in (("run", entry), ("run-js", entry.with_suffix(".js"))):
        launch(
            tmp_path,
            host,
            program,
            "--policy",
            policy,
            "--authority",
            "calendar",
            output="2024-02-29\n2000-02-29T22:45:00.123456Z\nclock refused\n",
        )


def test_installed_clock_samplings_require_separate_permissions(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node required for cross-host time verification")
    entry = write(
        tmp_path / "timeline.thirsty",
        'import "thirst::time" as t\n'
        "pour t.format_instant(t.parse_instant(t.now()))\n"
        "pour t.epoch_ms()\n",
    )
    rules = (
        'when action == "import" and target == "thirst::time" => ALLOW\n'
        'when action == "write" and target == "stdout" => ALLOW\n'
    )
    now_rule = 'when action == "read" and target == "thirst::time.now" => ALLOW\n'
    ms_rule = 'when action == "read" and target == "thirst::time.epoch_ms" => ALLOW\n'
    policy = write(
        tmp_path / "time.tarl", rules + now_rule + ms_rule + "when true => DENY\n"
    )
    launch(tmp_path, "build", entry, "--policy", policy)
    artifact = entry.with_suffix(".js")
    manifest = json.loads(
        entry.with_suffix(".manifest.json").read_text(encoding="utf-8")
    )
    for hook in ("now", "epoch_ms"):
        assert {"action": "read", "target": "thirst::time." + hook} in manifest[
            "build"
        ]["supported_effects"]
    options = ("--policy", policy, "--authority", "calendar")
    for host, program in (("run", entry), ("run-js", artifact)):
        lines = launch(tmp_path, host, program, *options).stdout.splitlines()
        assert len(lines) == 2 and lines[0].endswith("Z")
        assert abs(time_tools.parse_instant(lines[0]) // 1000 - int(lines[1])) < 30_000

    policy.write_text(rules + ms_rule + "when true => DENY\n", encoding="utf-8")
    launch(tmp_path, "build", entry, "--policy", policy)
    for host, program in (("run", entry), ("run-js", artifact)):
        launch(
            tmp_path,
            host,
            program,
            *options,
            code=2,
            output="",
            error="governance denied",
        )


def test_clock_deadline_stops_before_sampling(monkeypatch):
    request = envelope("when true => ALLOW", "clock-now")
    moments = iter([1, 10])
    monkeypatch.setenv("THIRSTY_JS_DEADLINE_NS", "10")
    monkeypatch.setattr(js_policy, "monotonic_ns", lambda: next(moments))

    def forbidden_read():
        pytest.fail("Clock sampled after its deadline")

    monkeypatch.setattr(js_policy, "now", forbidden_read)
    status, payload, errors = exchange(request, private_json=True)
    assert (status, payload) == (124, b"")
    assert "deadline" in errors
