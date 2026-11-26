"""Portable optional values preserve both absence and writable aliases."""

import shutil

import pytest

from utf.thirsty_lang import cli

from .test_js_source_modules import launch, write

IMPORT_AND_OUTPUT = (
    'when action == "write" and target == "stdout" => ALLOW\nwhen true => DENY\n'
)


def test_checker_preserves_the_optional_payload_choice():
    source = (
        "drink maybe: Quenched[Int] = quenched()\n"
        "maybe.value = 0\n"
        'maybe["value"] = none\n'
        'drink label: String = maybe["type"]\n'
        "drink extracted = condense maybe\n"
    )
    _, errors, _ = cli._check_source(source)
    assert not errors
    for invalid in (
        "drink required: Int = condense maybe",
        "drink required: Int = maybe.value",
        'drink required: Int = maybe["value"]',
        'maybe["value"] = "text"',
        'maybe.value = "text"',
        'maybe["type"] = none',
        "maybe.other = 1",
        "drink wrong = maybe[1]",
    ):
        _, errors, _ = cli._check_source(source + invalid + "\n")
        assert errors, invalid


def run_both(
    root, source_text, output, *, policy_text=IMPORT_AND_OUTPUT, code=0, error=None
):
    if shutil.which("node") is None:
        pytest.skip("Node required for cross-host optional value verification")
    source = write(root / "optional.thirsty", source_text)
    policy = write(root / "policy.tarl", policy_text)
    launch(root, "build", source, "--policy", policy)
    for host, program in (("run", source), ("run-js", source.with_suffix(".js"))):
        launch(
            root,
            host,
            program,
            "--policy",
            policy,
            "--authority",
            "tester",
            output=output,
            code=code,
            error=error,
        )


def test_empty_and_falsy_payloads_and_single_evaluation(tmp_path):
    run_both(
        tmp_path,
        'glass take() -> Quenched[Int] { pour "once"; return quenched(7) }\n'
        "drink amount: Quenched[Int] = quenched()\n"
        'thirsty ((condense amount) == none) { pour "empty" }\n'
        "amount.value = 0\n"
        "pour condense amount\n"
        'amount["value"] = none\n'
        'thirsty (amount["value"] == none) { pour "cleared" }\n'
        "drink flag: Quenched[Bool] = quenched(false)\n"
        'thirsty ((condense flag) == false) { pour "false retained" }\n'
        'thirsty ((condense flag) != none) { pour "false present" }\n'
        "flag.value = none\n"
        'thirsty (none == (condense flag)) { pour "flag cleared" }\n'
        'drink label: Quenched[String] = quenched("")\n'
        'thirsty ((condense label) == "") { pour "empty text retained" }\n'
        "pour condense take()\n"
        'pour condense {"value": 9}\n',
        "empty\n0\ncleared\nfalse retained\nfalse present\nflag cleared\nempty text retained\nonce\n7\n9\n",
    )


def test_nested_contract_survives_binding_and_mutation_through_any(tmp_path):
    run_both(
        tmp_path,
        'import "thirst::json" as codec\n'
        "drink child: Any = [1]\n"
        "drink record: Any = quenched(child)\n"
        "drink entries: Reservoir[Quenched[Reservoir[Int]]] = [record]\n"
        'spillage { push(child, "bad") } error { pour "first guarded" }\n'
        'spillage { record.value = ["bad"] } error { pour "replacement refused" }\n'
        'spillage { codec.set(record, "type", false) } error { pour "tag guarded" }\n'
        'spillage { record["extra"] = 10 } error { pour "shape guarded" }\n'
        "pour (condense record)[0]\n"
        "drink replacement: Any = [4]\n"
        "record.value = replacement\n"
        'spillage { replacement[0] = "bad" } error { pour "new alias guarded" }\n'
        "pour replacement[0]\n"
        "record.value = none\n"
        'thirsty ((condense record) == none) { pour "cleared" }\n',
        "first guarded\nreplacement refused\ntag guarded\nshape guarded\n1\nnew alias guarded\n4\ncleared\n",
        policy_text='when action == "import" and target == "thirst::json" => ALLOW\n'
        + IMPORT_AND_OUTPUT,
    )


def test_dynamic_shape_checks_apply_at_argument_and_return_boundaries(tmp_path):
    run_both(
        tmp_path,
        "glass inspect(value: Quenched[Int]) { pour condense value }\n"
        "glass construct(value: Any) -> Quenched[Int] { return quenched(value) }\n"
        'drink good: Any = {"type": "record", "value": 8}\n'
        'drink missing: Any = {"type": "record"}\n'
        'drink extra: Any = {"type": "record", "value": none, "extra": 1}\n'
        'drink bad_tag: Any = {"type": true, "value": none}\n'
        "inspect(good)\n"
        'spillage { inspect(missing) } error { pour "missing refused" }\n'
        'spillage { inspect(extra) } error { pour "extra refused" }\n'
        'spillage { inspect(bad_tag) } error { pour "tag refused" }\n'
        'spillage { construct("bad") } error { pour "return refused" }\n'
        'spillage { good.value = "bad" } error { pour "argument alias guarded" }\n'
        "inspect(good)\n",
        "8\nmissing refused\nextra refused\ntag refused\nreturn refused\nargument alias guarded\n8\n",
    )


def test_payload_construction_keeps_policy_denial_terminal(tmp_path):
    run_both(
        tmp_path,
        'glass effect() -> Int { pour "blocked"; return 8 }\n'
        'cleanup { spillage { drink value = quenched(effect()) } error { pour "caught" } } '
        'finally { pour "finalizer" }\n',
        "",
        policy_text="when true => DENY\n",
        code=2,
        error="governance denied",
    )


def test_standalone_compiler_refuses_governed_quenched_literal(tmp_path):
    source = write(tmp_path / "optional.thirsty", "drink x = quenched(1)\n")
    launch(
        tmp_path,
        "build",
        source,
        "--target",
        "js",
        "--allow-governance-loss",
        code=1,
        output="",
        error="QuenchedLiteral",
    )
