"""Verify exact CSV values, governed transport, and report publication."""

import csv
import json
import shutil
from io import StringIO

import pytest

from utf.thirsty_lang import csv_codec

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch, write

CSV_IMPORT = 'import "thirst::csv" as csv\n'
ALLOW_CSV = 'when action == "import" and target == "thirst::csv" => ALLOW\n'
STDOUT = 'when action == "write" and target == "stdout" => ALLOW\n'
DENY = "when true => DENY\n"


def test_exact_fields_and_interoperable_output():
    rows = [["", "name", "count"], ["a,\r\nb", '"λ"', "04"], ["\ufeff💧"], [""]]
    serialized = ',name,count\r\n"a,\r\nb","""λ""",04\r\n"\ufeff💧"\r\n""\r\n'
    assert csv_codec.stringify(rows) == serialized
    assert csv_codec.parse(serialized) == rows
    assert list(csv.reader(StringIO(serialized, newline=""), strict=True)) == rows
    assert csv_codec.parse('\ufeffalpha,\n\n,"β\nγ",') == [
        ["alpha", ""],
        [""],
        ["", "β\nγ", ""],
    ]
    assert csv_codec.parse("") == csv_codec.parse("\ufeff") == []
    assert csv_codec.stringify([]) == ""


@pytest.mark.parametrize(
    "malformed",
    ['"open', 'plain"quote', '"closed"follow', "row\rnext", "row\r", "x\x00", "\ud800"],
)
def test_malformed_input_releases_no_records(malformed):
    with pytest.raises(ValueError):
        csv_codec.parse("valid,row\n" + malformed)


@pytest.mark.parametrize("invalid", [None, 17, ["string"], [[]], [[False]], [["x", 4]]])
def test_serialization_requires_nonempty_text_rows(invalid):
    with pytest.raises(TypeError):
        csv_codec.stringify(invalid)


def test_codec_bounds_before_returning_partial_data():
    full_text = "💧" * (csv_codec.MAX_BYTES // 4)
    assert csv_codec.parse(full_text) == [[full_text]]
    with pytest.raises(ValueError, match="UTF-8 byte limit"):
        csv_codec.parse(full_text + "x")
    just_under = full_text[:-1] + "xx"
    assert (
        len(csv_codec.stringify([[just_under]]).encode("utf-8")) == csv_codec.MAX_BYTES
    )
    with pytest.raises(ValueError, match="UTF-8 byte limit"):
        csv_codec.stringify([[just_under + "x"]])
    with pytest.raises(ValueError, match="UTF-8 byte limit"):
        csv_codec.stringify([['"' * (csv_codec.MAX_BYTES // 2)]])
    assert len(csv_codec.parse("\n" * csv_codec.MAX_ROWS)) == csv_codec.MAX_ROWS
    with pytest.raises(ValueError, match="row limit"):
        csv_codec.parse("\n" * (csv_codec.MAX_ROWS + 1))
    with pytest.raises(ValueError, match="row limit"):
        csv_codec.stringify([[""]] * (csv_codec.MAX_ROWS + 1))
    full_row = [""] * csv_codec.MAX_COLUMNS
    assert csv_codec.parse(",".join(full_row)) == [full_row]
    with pytest.raises(ValueError, match="column or cell limit"):
        csv_codec.parse("," * csv_codec.MAX_COLUMNS)
    with pytest.raises(ValueError, match="column or cell limit"):
        csv_codec.stringify([full_row + [""]])
    full_table = [full_row] * (csv_codec.MAX_CELLS // csv_codec.MAX_COLUMNS)
    encoded = csv_codec.stringify(full_table)
    assert csv_codec.parse(encoded) == full_table
    with pytest.raises(ValueError, match="column or cell limit"):
        csv_codec.parse(encoded + "another")
    with pytest.raises(ValueError, match="column or cell limit"):
        csv_codec.stringify(full_table + [["another"]])


def test_both_hosts_use_same_exact_csv_and_recover_from_bad_input(tmp_path):
    source = CSV_IMPORT + r"""glass quote(value: String) -> String effects [] {
    drink rows: Reservoir[Reservoir[String]] = csv.parse(value)
    return csv.stringify(rows)
}
pour csv.parse(quote("label,count\n\"salt, blue\",04\n")) == [["label", "count"], ["salt, blue", "04"]]
pour csv.parse("a,\n\n") == [["a", ""], [""]]
spillage { csv.parse("a,\"missing"); pour "accepted" }
error { pour "malformed" }
spillage { csv.stringify([[1]]); pour "accepted" }
error { pour "wrong type" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW_CSV + STDOUT + DENY),
        output="True\nTrue\nmalformed\nwrong type\n",
    )


def test_transitive_csv_and_denied_import(tmp_path):
    library = write(
        tmp_path / "table.thirsty",
        CSV_IMPORT
        + "glass decode(value: String) effects [] { return csv.parse(value) }\n",
    )
    source = 'import "table.thirsty" as table\npour table.decode("a,b")[0][1]\n'
    imports = (
        f'when action == "import" and target == {json.dumps(str(library))} => ALLOW\n'
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, imports + ALLOW_CSV + STDOUT + DENY),
        output="b\n",
    )
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, imports + STDOUT + DENY),
        code=2,
        output="",
        error="thirst::csv",
    )


def test_both_hosts_enforce_decoded_and_serialized_limits(tmp_path):
    source = CSV_IMPORT + r"""pour length(csv.parse("\n" * 16384))
spillage { csv.parse("\n" * 16385); pour "accepted" }
error { pour "too many rows" }
spillage { csv.stringify([["\"" * 524288]]); pour "accepted" }
error { pour "escaped field too large" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, ALLOW_CSV + STDOUT + DENY),
        output="16384\ntoo many rows\nescaped field too large\n",
    )


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_report_reads_and_publishes_only_under_its_distinct_grants(tmp_path, host):
    if host == "run-js" and not shutil.which("node"):
        pytest.skip("Node is required for the governed report")
    source = write(
        tmp_path / "report.thirsty",
        CSV_IMPORT + """import "thirst::fs" as fs
drink rows = csv.parse(fs.read_file("sales.csv", 1048576))
drink report: Reservoir[Reservoir[String]] = [["item", "units"]]
for row in rows[1:] {
    thirsty (length(row) == 3 and row[2] == "approved") {
        push(report, [row[0], row[1]])
    }
}
fs.write_file_atomic("approved.csv", csv.stringify(report))
pour length(report) - 1
""",
    )
    input_file = tmp_path / "sales.csv"
    input_file.write_bytes(
        '\ufeffitem,units,state\r\n"soda, blue",04,approved\r\nwater,2,held\r\n'.encode(
            "utf-8"
        )
    )
    destination = tmp_path / "approved.csv"
    needed = (
        ALLOW_CSV
        + 'when action == "import" and target == "thirst::fs" => ALLOW\n'
        + 'when action == "read" and target == "thirst::fs.read_file:sales.csv" => ALLOW\n'
        + STDOUT
    )
    write_grant = 'when action == "write" and target == "thirst::fs.write_file_atomic:approved.csv" => ALLOW\n'
    for rules, allowed in ((needed + DENY, False), (needed + write_grant + DENY, True)):
        policy = write(tmp_path / "report.tarl", rules)
        program = source
        if host == "run-js":
            launch(tmp_path, "build", source, "--policy", policy)
            program = source.with_suffix(".js")
        launch(
            tmp_path,
            host,
            program,
            "--policy",
            policy,
            "--authority",
            "reviewer",
            **(
                {"output": "1\n"}
                if allowed
                else {"code": 2, "output": "", "error": "Governance denied"}
            ),
        )
        if allowed:
            assert destination.read_bytes() == b'item,units\r\n"soda, blue",04\r\n'
        else:
            assert not destination.exists()
            destination.write_bytes(b"previous report\r\n")
            launch(
                tmp_path,
                host,
                program,
                "--policy",
                policy,
                "--authority",
                "reviewer",
                code=2,
                output="",
                error="Governance denied",
            )
            assert destination.read_bytes() == b"previous report\r\n"
