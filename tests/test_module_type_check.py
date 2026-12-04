"""Check local exports and the exact source closure without running it."""

import pytest

from .test_js_source_modules import launch, write


def test_check_reads_transitive_exports_without_running_initializers(tmp_path):
    write(
        tmp_path / "lib" / "measure.thirsty",
        """glass scale(value: Int, factor: Int = 2) -> Int { return value * factor }
pour "an initializer"
""",
    )
    write(
        tmp_path / "facade.thirsty",
        """import "lib/measure.thirsty" as meter
glass answer() -> Int { return meter.scale(factor: 3, value: 4) }
""",
    )
    entry = write(
        tmp_path / "app.thirsty",
        """import "facade.thirsty" as lib
drink value: Int = lib.answer()
""",
    )
    before = set(tmp_path.rglob("*"))
    launch(tmp_path, "check", entry, output="Checked 3 source module(s).\n")
    assert set(tmp_path.rglob("*")) == before


@pytest.mark.parametrize(
    ("main", "message"),
    [
        ('drink answer = parts.double("two")', "E021"),
        ("drink answer = parts.double(1, 2)", "E030"),
        ("drink answer = parts.double(wrong: 2)", "Unknown named argument"),
        ("drink answer: String = parts.double(2)", "E021"),
        ("drink answer = parts.missing()", "module export 'missing'"),
        ("parts.double = 7", "module export 'double'"),
    ],
)
def test_checked_import_retains_argument_signature_return_and_members(
    tmp_path, main, message
):
    write(tmp_path / "parts.thirsty", "glass double(n: Int) -> Int { return n * 2 }\n")
    entry = write(
        tmp_path / "app.thirsty", 'import "parts.thirsty" as parts\n' + main + "\n"
    )
    result = launch(tmp_path, "check", entry, code=1, output="", error=message)
    assert "app.thirsty:2:" in result.stderr


def test_contract_failure_in_a_transitive_source_names_the_dependency(tmp_path):
    write(tmp_path / "sub" / "measure.thirsty", "glass count() -> Int { return 4 }\n")
    write(
        tmp_path / "sub" / "broken.thirsty",
        """import "measure.thirsty" as measure
glass answer() -> String { return measure.count() }
""",
    )
    entry = write(tmp_path / "app.thirsty", 'import "sub/broken.thirsty" as lib\n')
    result = launch(tmp_path, "check", entry, code=1, output="", error="E023")
    assert "sub/broken.thirsty:2:" in result.stderr


def test_repeated_imports_have_distinct_nominal_types(tmp_path):
    write(
        tmp_path / "records.thirsty",
        """struct Row { amount: Int }
glass amount(row: Row) -> Int { return row.amount }
""",
    )
    entry = write(
        tmp_path / "app.thirsty",
        """import "records.thirsty" as first
import "records.thirsty" as second
drink first_row = first.Row(5)
drink second_row = second.Row(7)
drink amount: Int = first.amount(first_row)
""",
    )
    launch(tmp_path, "check", entry, output="Checked 3 source module(s).\n")
    with entry.open("a", encoding="utf-8") as stream:
        stream.write("drink wrong: Int = first.amount(second_row)\n")
    launch(tmp_path, "check", entry, code=1, output="", error="E021")


def test_import_types_survive_module_reexports_and_flow_choices(tmp_path):
    write(tmp_path / "number.thirsty", "glass value() -> Int { return 7 }\n")
    write(tmp_path / "text.thirsty", 'glass value() -> String { return "yes" }\n')
    write(
        tmp_path / "facade.thirsty",
        'import "number.thirsty" as number\nimport "text.thirsty" as text\n',
    )
    entry = write(
        tmp_path / "app.thirsty",
        """import "facade.thirsty" as facade
drink value: Int = facade.number.value()
drink mut ns = facade.number
ns = facade.text
""",
    )
    launch(tmp_path, "check", entry, code=1, output="", error="E021")
    entry.write_text(
        """import "facade.thirsty" as facade
drink values = [facade.number, facade.text]
glass result(index: Int) -> Int { return values[index].value() }
""",
        encoding="utf-8",
    )
    launch(tmp_path, "check", entry, code=1, output="", error="E023")


def test_nested_local_import_cannot_silently_erase_type_checks(tmp_path):
    write(tmp_path / "parts.thirsty", "glass double(n: Int) -> Int { return n * 2 }\n")
    entry = write(
        tmp_path / "app.thirsty",
        'glass make() { import "parts.thirsty" as parts; return parts.double("wrong") }\n',
    )
    launch(tmp_path, "check", entry, code=1, output="", error="must be at module scope")


def test_locked_check_checks_exact_dependency_bytes(tmp_path):
    library = write(
        tmp_path / "scale.thirsty", "glass scale(n: Int) -> Int { return n }\n"
    )
    main = write(tmp_path / "app.thirsty", 'import "scale.thirsty" as scale\n')
    launch(tmp_path, "lock")
    launch(tmp_path, "check", main, "--locked", output="Checked 2 source module(s).\n")
    with library.open("a", encoding="utf-8") as stream:
        stream.write("// changed since locking\n")
    launch(
        tmp_path,
        "check",
        main,
        "--locked",
        code=1,
        output="",
        error="integrity check failed",
    )


def test_check_does_not_read_a_dependency_outside_the_portable_root(tmp_path):
    write(tmp_path / "outside.thirsty", "drink v = 1\n")
    root = tmp_path / "project"
    source = write(root / "main.thirsty", 'import "../outside.thirsty" as outside\n')
    launch(
        root, "check", source, code=1, output="", error="escapes the entry directory"
    )
