"""Container order and sharing are checked independently of policy JSON."""

import pytest

from utf.tarl.context import prepare_context
from utf.tarl.core import PolicyParser
from utf.tarl.runtime import TarlRuntime
from utf.tarl.spec import TarlVerdict
from utf.thirsty_lang.governed_values import (
    governed_checkpoint,
    project_governed_context,
)
from utf.thirsty_lang.interpreter import GovernanceViolation, Interpreter

from .test_function_effect_bounds import compile_program, run_both
from .test_governed_value_integrity import parse


@pytest.mark.parametrize(
    ("argument", "mutation"),
    [
        ('[{"b": 1, "a": 2}]', 'sample[0] = {"a": 2, "b": 1}'),
        ('[{"10": 1, "2": 2}]', 'sample[0] = {"2": 2, "10": 1}'),
        ("[shared, shared]", "sample[0] = [1]"),
        ("[[1], [1]]", "sample[0] = sample[1]"),
        ("[record, record]", 'sample[0] = {"name": 1}'),
    ],
)
@pytest.mark.parametrize(
    ("clause", "output", "phase"),
    [
        ("requires mutate(data)", "", "entry"),
        ("ensures mutate(result)", "body\n", "exit"),
    ],
)
def test_governed_calls_reject_order_and_sharing_changes(
    tmp_path, argument, mutation, clause, output, phase
):
    source = f"""glass mutate(sample) -> Bool {{
    {mutation}
    return true
}}
glass count(data) {clause} {{
    pour "body"
    return data
}}
drink shared = [1]
drink record = {{"name": 1}}
count({argument})
pour "handoff"
"""
    entries = compile_program(tmp_path, source)
    run_both(
        tmp_path, *entries, code=2, output=output, error=f"{phase} context changed"
    )


def test_equivalent_replacement_and_stable_sharing_remain_admissible(tmp_path):
    source = """glass copy(sample) -> Bool {
    sample[0] = {"b": 1, "a": 2}
    return true
}
glass count(data, aliases) requires copy(data) ensures copy(result) {
    pour "body"
    return data
}
drink shared = [1]
count([{"b": 1, "a": 2}], [shared, shared])
pour "handoff"
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="body\nhandoff\n")


def test_policy_source_reordering_in_place_gets_a_distinct_integrity_denial():
    data = {"first": 1, "second": 2}
    original = prepare_context({"data": data}).original_context_hash
    runtime = TarlRuntime(PolicyParser.parse("when true => ALLOW"))
    machine = Interpreter()
    machine.attach_tarl(runtime).set_authority("operator")
    seen = []

    def reorder():
        first = data.pop("first")
        data["first"] = first
        return True

    try:
        runtime.register_source("reorder", reorder)
        machine.env.define("body", lambda: seen.append(True))
        take = machine.interpret(
            parse("glass take(data) requires true { body() }\ntake")
        )
        with pytest.raises(GovernanceViolation, match="dictionary order") as denied:
            take(data)
        assert not seen
        assert list(data) == ["second", "first"]
        proof = denied.value.proof
        assert proof.verdict is TarlVerdict.DENY
        trace = proof.trace[0]
        assert (
            trace["expected_context_hash"] == trace["observed_context_hash"] == original
        )
        assert trace["kind"] == "governed-context-integrity"
    finally:
        machine.executor.shutdown(wait=True)
        runtime.shutdown()


def test_nested_sharing_is_local_and_immutable_wrappers_are_transparent():
    data = [1]
    first = {"arg": (data, b"bytes"), "other": {"nested": data}}
    split = {"arg": (data, b"bytes"), "other": {"nested": [1]}}
    baseline = governed_checkpoint(first)
    assert baseline == governed_checkpoint(first)
    assert baseline != governed_checkpoint(split)
    assert baseline.context_hash == governed_checkpoint(split).context_hash
    assert project_governed_context(first) == project_governed_context(split)
    assert "nested" not in repr(baseline)
    repeated = (1, 2)
    assert governed_checkpoint({"arg": [repeated, repeated]}) == governed_checkpoint(
        {"arg": [tuple(iter(repeated)), tuple(iter(repeated))]}
    )
