"""CSV result accounting, transport and publication on both governed hosts."""

import io
import json
from contextlib import closing
from pathlib import Path

import pytest

from utf.thirsty_lang import csv_codec, js_policy
from utf.thirsty_lang.execution import (
    TOTAL_SEQUENCE_LIMIT_ERROR,
    ExecutionDomain,
    ExecutionLimits,
    ExecutionStopped,
    charge_sequence_result,
)
from utf.thirsty_lang.js_stdlib import GUEST_OPERATION_FAILED, SEQUENCE_STOP_STATUS

from .test_js_source_modules import launch, write
from .test_portable_csv import ALLOW_CSV, CSV_IMPORT, DENY, STDOUT
from .test_total_sequence_limit import run_sequences


@pytest.mark.parametrize(
    ("expression", "cost", "size"),
    [
        ('csv.parse("a,💧")', 6, 1),
        ('csv.stringify([["a","💧"]])', 6, 5),
        (r'csv.parse("\n")', 2, 1),
        (r'csv.stringify([[""]])', 4, 4),
        (r'csv.parse("\"a\"\"b\",")', 6, 1),
        (r'csv.stringify([["a\"b", ""]])', 9, 9),
    ],
)
def test_one_short_stops_before_guest_recovery(tmp_path, expression, cost, size):
    program = (
        CSV_IMPORT
        + f"""spillage {{ pour size({expression}) }} error {{ pour "caught" }}
pour "continued"
"""
    )
    run_sequences(tmp_path, program, cost, output=f"{size}\ncontinued\n")
    run_sequences(tmp_path, program, cost - 1, stopped=True)


def test_guide_round_trip_spends_one_allowance(tmp_path):
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split("### CSV result costs\n", 1)[1]
    program = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    run_sequences(tmp_path, program, 12, output="5\n")
    run_sequences(tmp_path, program, 11, stopped=True)


def test_no_result_cost_for_empty_documents_or_bad_data(tmp_path):
    program = (
        CSV_IMPORT + r"""spillage { csv.parse("row\n\"bad") } error { pour "caught" }
pour size(csv.parse(""))
pour size(csv.stringify(csv.parse(@"\u{FEFF}")))
"""
    )
    run_sequences(tmp_path, program, 0, output="caught\n0\n0\n")


def test_failed_parse_does_not_refund_prior_results(tmp_path):
    program = CSV_IMPORT + r"""drink input = "a" + "b"
spillage { csv.parse("x\n\"bad") } error { pour size(csv.parse(input)) }
"""
    run_sequences(tmp_path, program, 6, output="1\n")
    run_sequences(tmp_path, program, 5, stopped=True)


@pytest.mark.parametrize(
    ("operation", "value", "expected", "units", "steps"),
    [
        (csv_codec.parse, "a,💧", [["a", "💧"]], 6, 4),
        (csv_codec.parse, '\ufeff"a""b",\r\n\n', [['a"b', ""], [""]], 8, 6),
        (csv_codec.parse, "💧" * 256, [["💧" * 256]], 514, 3),
        (csv_codec.parse, "💧" * 257, [["💧" * 257]], 516, 4),
        (csv_codec.stringify, [["a", "💧"]], "a,💧\r\n", 6, 5),
        (csv_codec.stringify, [["\ufeff"], [""]], '"\ufeff"\r\n""\r\n', 9, 5),
        (csv_codec.stringify, [["💧" * 257]], "💧" * 257 + "\r\n", 516, 4),
        (csv_codec.stringify, [['a"\nb', ""]], '"a""\nb",\r\n', 10, 4),
    ],
)
def test_exact_step_and_result_charges(operation, value, expected, units, steps):
    limits = ExecutionLimits(max_steps=steps, max_total_sequence_units=units)
    with closing(ExecutionDomain(limits)) as domain:
        with (
            pytest.raises(ExecutionStopped, match=TOTAL_SEQUENCE_LIMIT_ERROR),
            domain.enter(),
        ):
            assert operation(value) == expected
            assert domain.remaining_steps() == 0
            charge_sequence_result(1)
        with domain.enter():
            assert operation(value) == expected


def test_malformed_or_oversize_result_keeps_format_error():
    with (
        closing(ExecutionDomain(ExecutionLimits(max_total_sequence_units=0))) as domain,
        domain.enter(),
    ):
        with pytest.raises(ValueError, match="unterminated"):
            csv_codec.parse('a,b\n"')
        with pytest.raises(ValueError, match="column"):
            csv_codec.parse("," * csv_codec.MAX_COLUMNS)
        with pytest.raises(ValueError, match="byte limit"):
            csv_codec.stringify([['"' * (csv_codec.MAX_BYTES // 2)]])
        with pytest.raises(TypeError, match="nonempty"):
            csv_codec.stringify([["valid"], []])
        assert csv_codec.parse("\ufeff") == []


def exchange(op, value, policy="when true => ALLOW", **options):
    envelope = dict(op=op, value=value, authority="reader", policy=policy, **options)
    reply, errors = io.BytesIO(), io.StringIO()
    status = js_policy._serve(
        io.BytesIO(json.dumps(envelope).encode()), reply, errors, private_json=True
    )
    return status, reply.getvalue(), errors.getvalue()


@pytest.mark.parametrize(
    ("op", "value", "expected"),
    [
        ("csv-parse", "a,💧", [["a", "💧"]]),
        ("csv-stringify", [["a", "💧"]], "a,💧\r\n"),
    ],
)
def test_broker_checks_policy_then_budget_before_reply(op, value, expected):
    status, output, error = exchange(op, value, result_units=5)
    assert (status, output) == (SEQUENCE_STOP_STATUS, b"")
    assert TOTAL_SEQUENCE_LIMIT_ERROR in error
    for options in (
        {},
        {"result_units": 6},
        {"result_units": csv_codec.MAX_RESULT_UNITS},
    ):
        status, output, error = exchange(op, value, **options)
        assert (status, json.loads(output), error) == (0, expected, "")
    status, output, error = exchange(op, value, policy=DENY, result_units=0)
    assert (status, output) == (2, b"")
    assert "import" in error and TOTAL_SEQUENCE_LIMIT_ERROR not in error


@pytest.mark.parametrize(
    "invalid", [-1, True, 0.5, "1", None, csv_codec.MAX_RESULT_UNITS + 1]
)
def test_broker_rejects_invalid_result_limit(invalid):
    assert exchange("csv-parse", "a", result_units=invalid) == (
        1,
        b"",
        "Invalid governed Node broker setup\n",
    )


def test_malformed_document_is_still_a_guest_error():
    status, output, error = exchange("csv-parse", 'a,"', result_units=0)
    assert (status, output) == (GUEST_OPERATION_FAILED, b"")
    assert "unterminated" in error


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_csv_report_requires_budget_and_write_permission(tmp_path, host):
    source = write(
        tmp_path / "report.thirsty",
        CSV_IMPORT + r"""import "thirst::fs" as fs
spillage {
    drink rows = csv.parse(@"a,\u{1F4A7}")
    fs.write_file_atomic("report.csv", csv.stringify(rows))
    pour "published"
} error { pour "caught" }
""",
    )
    permit = 'when action == "write" and target == "thirst::fs.write_file_atomic:report.csv" => ALLOW\n'
    imports = (
        ALLOW_CSV + 'when action == "import" and target == "thirst::fs" => ALLOW\n'
    )
    report = tmp_path / "report.csv"
    for units, grant, code, error in (
        (11, permit, 1, TOTAL_SEQUENCE_LIMIT_ERROR),
        (12, "", 2, "Governance denied"),
        (12, permit, 0, None),
    ):
        report.write_bytes(b"prior report\n")
        policy = write(tmp_path / "report.tarl", imports + STDOUT + grant + DENY)
        entry = source
        if host == "run-js":
            launch(tmp_path, "build", source, "--policy", policy)
            entry = source.with_suffix(".js")
        names = set(tmp_path.iterdir())
        launch(
            tmp_path,
            host,
            entry,
            "--policy",
            policy,
            "--authority",
            "reviewer",
            "--max-total-sequence-units",
            units,
            code=code,
            error=error,
            output="published\n" if code == 0 else "",
        )
        assert report.read_bytes() == (
            "a,💧\r\n".encode() if code == 0 else b"prior report\n"
        )
        assert set(tmp_path.iterdir()) == names
