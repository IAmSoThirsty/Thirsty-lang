"""Typed opaque task handles, pipeline fallbacks and retained field aliases."""

import shutil
from pathlib import Path

import pytest

from utf.thirsty_lang.typesys import IntType, TaskType, TupleType

from .test_async_dns import run_hosts as run_dns
from .test_cascade_type_conformance import inspect_source
from .test_js_source_modules import launch, write


@pytest.mark.parametrize(
    "annotation", ["Task[Any]", "Task[Tuple[String]]", "Task[Dict[String, Any]]"]
)
@pytest.mark.parametrize(
    ("operation", "code"),
    [
        ("job()", "E031"),
        ("job.value", "E901"),
        ("job.value = 3", "E901"),
        ("drink bad: String = 7 | job", "E021"),
        ("drink bad: Int = 7 -> job", "E021"),
        ("drink other = 7 -> job\nother()", "E031"),
    ],
)
def test_known_handles_are_opaque_and_not_callable(annotation, operation, code):
    source = f"glass handle(job: {annotation}) {{\n{operation}\n}}"
    _, _, errors = inspect_source(source)
    assert [error.code for error in errors] == [code]
    assert errors[0].span[0] == 1 + len(operation.splitlines())


def test_task_stage_preserves_the_actual_fallback_types():
    checker, _, errors = inspect_source(
        'import "thirst::async_dns" as dns\n'
        'drink pending = dns.begin("localhost")\n'
        "drink keep = 7 | pending\n"
        "drink selected = 8 -> pending\n"
    )
    assert not errors
    assert isinstance(checker.scope.lookup("keep")["type"], IntType)
    task = checker.scope.lookup("selected")["type"]
    assert isinstance(task, TaskType)
    assert isinstance(task.type_args[0], TupleType)


@pytest.mark.parametrize(
    "stmt", ["x()", "x.value", "x.value = 4", "drink s: String = 7 | x"]
)
def test_dynamic_any_keeps_its_runtime_checks(stmt):
    _, _, errors = inspect_source(f"glass use(x: Any) {{\n{stmt}\n}}")
    assert not errors


def test_task_pipeline_selects_the_handle_without_consuming_it(tmp_path):
    run_dns(
        tmp_path,
        """drink pending = dns.begin("localhost")
drink selected: Task[Tuple[String]] = 8 -> pending
drink keep: Int = 7 | selected
pour keep
pour dns.cancel(selected)
""",
        output="7\nTrue\n",
    )


@pytest.mark.parametrize(
    "stmt,code", [("pending()", "E031"), ("pending.value", "E901")]
)
def test_static_misuse_rejected_before_printing_or_requesting_a_task(
    tmp_path, stmt, code
):
    source = write(
        tmp_path / "invalid.thirsty",
        'import "thirst::async_dns" as dns\npour "entered"\n'
        f'drink pending = dns.begin("localhost")\n{stmt}\n',
    )
    policy = write(tmp_path / "deny.tarl", "when true => DENY\n")
    for command in ("run", "build"):
        launch(
            tmp_path, command, source, "--policy", policy, code=1, output="", error=code
        )
    assert not source.with_suffix(".js").exists()
    assert not source.with_suffix(".manifest.json").exists()


@pytest.mark.parametrize("replace", [False, True])
def test_guide_nested_struct_alias_contract_on_both_hosts(tmp_path, replace):
    if not shutil.which("node"):
        pytest.skip("Node required for governed host parity")
    guide = Path(__file__).resolve().parents[1] / "docs" / "GENERAL_PURPOSE_LANGUAGE.md"
    section = guide.read_text(encoding="utf8").split(
        "### Nested values in a struct field\n", 1
    )[1]
    program = section.split("~~~thirsty\n", 1)[1].split("~~~", 1)[0]
    if replace:
        assert program.count("drink row = new Record(other)") == 1
        program = program.replace(
            "drink row = new Record(other)",
            'drink row = new Record({"items":[3]})\nrow.data = other',
        )
    source = write(tmp_path / "field.thirsty", program)
    policy = write(
        tmp_path / "print.tarl",
        'when action == "write" and target == "stdout" => ALLOW\nwhen true => DENY\n',
    )
    launch(tmp_path, "build", source, "--policy", policy)
    for cmd, path in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            tmp_path,
            cmd,
            path,
            "--policy",
            policy,
            "--authority",
            "reader",
            output="rejected\n2\n",
        )


def test_actual_error_field_still_rejects_wrong_value():
    _, _, errors = inspect_source(
        "struct Failure { issue: Error }\n"
        "glass update(failure: Failure) { failure.issue = 42 }"
    )
    assert [e.code for e in errors] == ["E021"]


def test_unresolved_member_cannot_hide_a_second_choice_with_a_real_field():
    _, _, errors = inspect_source(
        "struct Row { value: String }\n"
        "glass update(task: Task[Any], row: Row) {\n"
        "drink choice = [task, row]\nchoice[0].value = 42\n}"
    )
    assert sorted(e.code for e in errors) == ["E021", "E901"]
    assert any("String" in e.message for e in errors)
