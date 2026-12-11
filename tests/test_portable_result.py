"""Result variants and payload contracts preserve ordinary failures across hosts."""

import shutil

import pytest

from utf.tarl.context import prepare_context
from utf.tarl.spec import TarlVerdict
from utf.thirsty_lang import cli
from utf.thirsty_lang.formatter import format_program
from utf.thirsty_lang.governed_values import (
    NATIVE_MARKER,
    NATIVE_PROFILE,
    GovernedValueError,
    project_governed_context,
)
from utf.thirsty_lang.result_value import ResultValue

from .test_governed_value_integrity import (
    make_interpreter_fixture as make_interpreter_fixture,
)
from .test_governed_value_integrity import parse
from .test_js_source_modules import launch, write

ALLOW_OUTPUT = (
    'when action == "write" and target == "stdout" => ALLOW\nwhen true => DENY\n'
)


def test_contextual_constructor_formats_without_capturing_result_identifiers():
    source = (
        "glass use(result: Int) -> Int { return result }\n"
        "glass ok(n: Int) -> Int { return n }\n"
        "drink result = 4\n"
        "result\n"
        "ok(result)\n"
        "drink success: Result[Int, String] = result ok(use(result))\n"
        'drink failure: Result[Int, String] = result err("missing")\n'
        "drink flag: Bool = success.is_ok\n"
    )
    program, errors, _ = cli._check_source(source)
    assert not errors
    formatted = format_program(program)
    assert "result ok(use(result))" in formatted
    assert 'result err("missing")' in formatted
    _, errors, _ = cli._check_source(formatted)
    assert not errors


@pytest.mark.parametrize(
    "source",
    [
        'drink n: Result[Int, String] = result ok("bad")',
        "drink n: Result[Int, String] = result err(7)",
        "drink n: Result[Int, String] = result ok(7)\nn.value = 8",
        "drink n: Result[Int, String] = result ok(7)\ndrink value: Int = n.value",
        "drink n = result ok(7)\nn.status",
        "drink n = result err()",
    ],
)
def test_checker_rejects_invalid_results(source):
    _, errors, _ = cli._check_source(source)
    assert errors


def run_both(
    root, source_text, output, *, policy_text=ALLOW_OUTPUT, code=0, error=None
):
    if shutil.which("node") is None:
        pytest.skip("Node required for cross-host Result verification")
    entry = write(root / "outcomes.thirsty", source_text)
    policy = write(root / "policy.tarl", policy_text)
    launch(root, "build", entry, "--policy", policy)
    for host, program in (("run", entry), ("run-js", entry.with_suffix(".js"))):
        launch(
            root,
            host,
            program,
            "--policy",
            policy,
            "--authority",
            "worker",
            output=output,
            code=code,
            error=error,
        )


def test_success_failure_and_falsy_payloads(tmp_path):
    run_both(
        tmp_path,
        "glass assess(qty: Int) -> Result[Int, String] effects [] {\n"
        "    thirsty (qty > 0) { return result ok(qty * 2) }\n"
        '    return result err("missing")\n'
        "}\n"
        'glass once() -> Int { pour "once"; return 0 }\n'
        "drink success = assess(4)\n"
        "drink failure = assess(0)\n"
        "thirsty (success.is_ok) { pour success.unwrap() }\n"
        "thirsty (failure.is_err) { pour failure.unwrap_error() }\n"
        'thirsty (failure.value == none) { pour "no output value" }\n'
        'thirsty (success.error == none) { pour "no error" }\n'
        "drink nil: Result[Void, String] = result ok(none)\n"
        'thirsty (nil.is_ok and nil.value == none) { pour "present nil" }\n'
        "drink zero: Result[Int, String] = result ok(once())\n"
        "pour zero.value\n"
        'spillage { failure.unwrap() } error { pour "wrong variant refused" }\n'
        'pour result err("missing")\n'
        'thirsty ((result ok(7)) == (result ok(7))) { pour "equal" }\n'
        'thirsty ((result ok(7)) != (result err(7))) { pour "variant differs" }\n',
        "8\nmissing\nno output value\nno error\npresent nil\nonce\n0\nwrong variant refused\nresult err('missing')\nequal\nvariant differs\n",
    )


def test_dynamic_bindings_enforce_variant_and_preserve_aliases_atomically(tmp_path):
    run_both(
        tmp_path,
        "glass consume(value: Result[Reservoir[Int], String]) { pour value.unwrap()[0] }\n"
        "glass construct(value: Any) -> Result[Int, String] { return result ok(value) }\n"
        "drink child: Any = [1]\n"
        "drink good: Any = result ok(child)\n"
        "drink bad: Any = result err(7)\n"
        'drink counterfeit: Any = {"is_ok": true, "value": [1]}\n'
        "spillage { drink bad_list: Reservoir[Result[Reservoir[Int], String]] = [good, bad] } "
        'error { pour "later variant refused" }\n'
        'child[0] = "still unbound"\n'
        'spillage { consume(counterfeit) } error { pour "counterfeit refused" }\n'
        "child[0] = 5\n"
        "consume(good)\n"
        'spillage { child[0] = "bad" } error { pour "payload guarded" }\n'
        'spillage { good.value = [8] } error { pour "variant immutable" }\n'
        'spillage { construct("bad") } error { pour "return refused" }\n'
        "consume(good)\n",
        "later variant refused\ncounterfeit refused\n5\npayload guarded\nvariant immutable\nreturn refused\n5\n",
    )


def test_distinct_results_compare_with_a_shared_cyclic_payload(tmp_path):
    run_both(
        tmp_path,
        "drink child: Any = [none]\n"
        "child[0] = child\n"
        "drink first = result ok(child)\n"
        "drink second = result ok(child)\n"
        'thirsty (first == second) { pour "equal shared payload" }\n',
        "equal shared payload\n",
    )


def test_result_does_not_convert_policy_denial_to_failure_data(tmp_path):
    run_both(
        tmp_path,
        'glass publish() { pour "blocked" }\n'
        'cleanup { spillage { drink r = result err(publish()) } error { pour "handled" } } '
        'finally { pour "finished" }\n',
        "",
        policy_text="when true => DENY\n",
        code=2,
        error="governance denied",
    )


def test_governed_reference_result_proof_binds_intrinsic_variant(make_interpreter):
    machine = make_interpreter()
    value = machine.interpret(
        parse(
            "glass plan() -> Result[Int, String] ensures result.is_err { "
            'return result err("missing") }\nplan()'
        )
    )
    projection = project_governed_context({"result": value})
    assert projection == {
        "result": {
            NATIVE_MARKER: {
                "profile": NATIVE_PROFILE,
                "kind": "result",
                "name": "Result",
            },
            "variant": "err",
            "payload": "missing",
        }
    }
    assert machine._last_proof.verdict is TarlVerdict.ALLOW
    assert (
        machine._last_proof.original_context_hash
        == prepare_context(projection).original_context_hash
    )
    with pytest.raises(GovernedValueError, match="reserved native metadata"):
        project_governed_context(projection)
    cyclic = []
    result = ResultValue(True, cyclic)
    cyclic.append(result)
    with pytest.raises(GovernedValueError, match="cyclic"):
        project_governed_context({"result": result})


def test_standalone_build_refuses_result_literal(tmp_path):
    entry = write(tmp_path / "outcomes.thirsty", "drink n = result ok(1)\n")
    launch(
        tmp_path,
        "build",
        entry,
        "--target",
        "js",
        "--allow-governance-loss",
        code=1,
        output="",
        error="ResultLiteral",
    )
