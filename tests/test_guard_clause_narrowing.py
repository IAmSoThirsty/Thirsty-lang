"""Verify refinements on every path that reaches the next statement."""

import pytest

from .test_branch_narrowing import check, run_both


def test_guard_return_narrows_after_else_if_and_after_else(tmp_path):
    run_both(
        tmp_path,
        """glass score(box: Quenched[Int], early: Bool) -> Int {
    drink amount = condense box
    thirsty (early) { return -2 } hydrated thirsty (amount == none) { return -1 }
    return amount + 1
}
glass inverse(box: Quenched[Int]) -> Int {
    drink amount = condense box
    thirsty (amount != none) { drink observed: Int = amount } hydrated { return -1 }
    return amount + 1
}
pour score(quenched(7), false)
pour score(quenched(), false)
pour score(quenched(7), true)
pour inverse(quenched(4))
pour inverse(quenched())
""",
        "8\n-1\n-2\n5\n-1\n",
    )


def test_all_continuing_arms_agree_on_outer_binding(tmp_path):
    run_both(
        tmp_path,
        """glass score(box: Quenched[Int], alternate: Bool) -> Int {
    drink amount = condense box
    thirsty (alternate) {
        thirsty (amount == none) { return -1 }
    } hydrated {
        thirsty (none == amount) { return -2 }
    }
    drink exact: Int = amount
    return exact + 1
}
pour score(quenched(4), true)
pour score(quenched(4), false)
pour score(quenched(), true)
pour score(quenched(), false)
""",
        "5\n5\n-1\n-2\n",
    )


def test_throw_guard_narrows_result_and_can_be_caught_by_the_caller(tmp_path):
    run_both(
        tmp_path,
        """glass unwrap_report(report: Result[Int, String]) -> Int {
    thirsty (report.is_err) { throw report.error }
    return report.value
}
pour unwrap_report(result ok(4))
spillage { pour unwrap_report(result err("missing")) }
error { pour "recovered" }
""",
        "4\nrecovered\n",
    )


@pytest.mark.parametrize(
    "body",
    [
        "thirsty (saved == none) { drink missing = true }",
        "thirsty (saved == none and flag) { return -1 }",
        "thirsty (saved == none) { glass inner() { return 0 } }",
        'thirsty (saved == none) { spillage { throw "missing" } error { drink caught = true } }',
        "refill (flag) { thirsty (saved == none) { return -1 }\n drink valid: Int = saved }",
        (
            "thirsty (flag) {\n"
            "    drink other: Quenched[Int] = quenched(3)\n"
            "    drink saved = condense other\n"
            "    thirsty (saved == none) { return -1 }\n"
            "} hydrated { thirsty (saved == none) { return -2 } }"
        ),
    ],
)
def test_a_live_path_without_a_fact_prevents_narrowing(body):
    errors = check(
        "glass score(box: Quenched[Int], flag: Bool) -> Int {\n"
        "    drink saved = condense box\n"
        f"    {body}\n"
        "    return saved\n"
        "}\n"
    )
    assert [item.code for item in errors] == ["E023"], errors


def test_later_local_shadow_replaces_an_inherited_continuation_fact():
    errors = check(
        "glass score(box: Quenched[Int]) -> Int {\n"
        "    drink saved = condense box\n"
        "    thirsty (true) {\n"
        "        thirsty (saved == none) { return -1 }\n"
        '        drink saved = "shadow"\n'
        "        return saved\n"
        "    }\n"
        "    return 0\n"
        "}\n"
    )
    assert [item.code for item in errors] == ["E023"], errors


@pytest.mark.parametrize(
    "body",
    [
        "drink mut saved = condense box\n    thirsty (saved == none) { return -1 }\n"
        "    box.value = none\n    saved = condense box\n    return saved",
        "thirsty ((condense box) == none) { return -1 }\n"
        "    box.value = none\n    return condense box",
        "drink saved = condense box\n    thirsty (saved == none) { return -1 }\n"
        "    glass deferred() -> Int { return saved }\n    return deferred()",
    ],
)
def test_continuation_facts_require_stable_bindings_in_the_current_call(body):
    errors = check("glass score(box: Quenched[Int]) -> Int {\n    " + body + "\n}")
    assert [item.code for item in errors] == ["E023"], errors


def test_import_alias_cannot_replace_the_checked_binding():
    errors = check(
        "glass score(box: Quenched[Int]) -> Int {\n"
        "    drink saved = condense box\n"
        "    thirsty (saved == none) { return -1 }\n"
        '    import "other.thirsty" as saved\n'
        "    return saved\n"
        "}\n"
    )
    assert [item.code for item in errors] == ["E010"], errors


def test_continuation_type_facts_do_not_authorize_effects(tmp_path):
    run_both(
        tmp_path,
        """glass publish(box: Quenched[Int]) -> Void {
    drink saved = condense box
    thirsty (saved == none) { return }
    drink exact: Int = saved
    pour exact
}
publish(quenched(5))
""",
        "",
        policy_text="when true => DENY\n",
        code=2,
        error="governance denied",
    )
