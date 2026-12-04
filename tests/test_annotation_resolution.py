"""Checked source never treats an unresolved annotation as explicit Any."""

import pytest

from .test_branch_narrowing import check
from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch, policy_file, write


@pytest.mark.parametrize(
    ("source", "name"),
    [
        ("drink value: Entyr = 1", "type name 'Entyr'"),
        ("glass echo(value: Entyr) { return value }", "type name 'Entyr'"),
        ("glass make() -> Entyr {}", "type name 'Entyr'"),
        ("drink call = glass(value: Entyr) { return value }", "type name 'Entyr'"),
        ("struct Record { value: Reservoir[Entyr] }", "type name 'Entyr'"),
        ("fountain Record { value: Entyr }", "type name 'Entyr'"),
        ("drink values: Dict[String, Rservoir[Int]] = {}", "generic type 'Rservoir'"),
        ("drink value: Int[String] = 2", "generic type 'Int'"),
        ("drink Alias: Any = 1\ndrink value: Alias", "type name 'Alias'"),
    ],
)
def test_unknown_annotation_identifies_the_name_once_at_its_declaration(source, name):
    diagnostics = [item for item in check(source) if item.code == "E026"]
    assert len(diagnostics) == 1
    error = diagnostics[0]
    assert error.severity == "error" and name in error.message
    expected_column = (
        source.index("glass") + 1 if source.startswith("drink call") else 1
    )
    assert error.span[:2] == (source.count("\n") + 1, expected_column)


def test_known_forward_nominals_and_earlier_aliases_resolve_on_both_hosts(tmp_path):
    source = """glass forward(value: Later) -> Later { return value }
struct Later { value: Int }
drink Entry = Later
glass through_alias(values: Reservoir[Entry]) -> Entry { return values[0] }
drink runtime: Any = Later(6)
pour forward(runtime).value
pour through_alias([Later(7)]).value
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="6\n7\n")


@pytest.mark.parametrize(
    ("nominal", "annotation", "wrong_value"),
    [
        ("Later", "Later", "'wrong'"),
        ("Later", "Reservoir[Later]", "['wrong']"),
        ("Int", "Int", "1"),
        ("Int", "Reservoir[Int]", "[1]"),
    ],
)
def test_forward_type_without_runtime_identity_cannot_admit_a_value(
    tmp_path, nominal, annotation, wrong_value
):
    source = f"""glass guarded(value: {annotation}) {{ pour "unexpected body" }}
drink invoke: Any = guarded
spillage {{ invoke({wrong_value}) }} error {{ pour "rejected" }}
struct {nominal} {{ value: String }}
pour "continued"
"""
    run_both(
        tmp_path, *compile_program(tmp_path, source), output="rejected\ncontinued\n"
    )


def test_failed_annotation_cannot_produce_or_run_a_governed_artifact(tmp_path):
    program = 'pour "unexpected"\ndrink value: Int = 1\n'
    source, artifact, policy = compile_program(tmp_path, program)
    previous = artifact.read_bytes()
    previous_manifest = source.with_suffix(".manifest.json").read_bytes()
    write(source, program.replace("Int", "Intt"))
    for verb, entry in (("run", source), ("build", source), ("run-js", artifact)):
        launch(
            tmp_path, verb, entry, "--policy", policy, code=1, output="", error="[E026]"
        )
    assert artifact.read_bytes() == previous
    assert source.with_suffix(".manifest.json").read_bytes() == previous_manifest


def test_imported_annotation_is_checked_before_module_effects(tmp_path):
    source = 'pour "unexpected"\ndrink value: Int = 1\n'
    dependency = write(tmp_path / "dependency.thirsty", source)
    entry = write(
        tmp_path / "entry.thirsty", 'import "dependency.thirsty" as dependency\n'
    )
    allowed = policy_file(tmp_path, dependency)
    launch(tmp_path, "build", entry, "--policy", allowed)
    artifact = entry.with_suffix(".js")
    previous = artifact.read_bytes()
    write(dependency, source.replace("Int", "Intt"))
    for verb, path in (("run", entry), ("build", entry), ("run-js", artifact)):
        result = launch(
            tmp_path,
            verb,
            path,
            "--policy",
            allowed,
            code=1,
            output="",
            error="[E026]",
        )
        assert "dependency.thirsty" in result.stderr and "Intt" in result.stderr
    assert artifact.read_bytes() == previous


def test_bare_reservoir_uses_any_elements_but_checks_the_container(tmp_path):
    source = """glass identity(values: Reservoir) -> Reservoir { return values }
drink dynamic: Any = identity
pour length(dynamic([1, "two"]))
spillage { dynamic(false) } error { pour "wrong container" }
"""
    run_both(
        tmp_path, *compile_program(tmp_path, source), output="2\nwrong container\n"
    )


def test_nominal_declaration_can_shadow_bare_wrapper_name(tmp_path):
    source = """struct Reservoir { value: Int }
glass read(record: Reservoir) -> Int { return record.value }
drink dynamic: Any = read
pour dynamic(Reservoir(3))
spillage { dynamic([4]) } error { pour "wrong nominal" }
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="3\nwrong nominal\n")
