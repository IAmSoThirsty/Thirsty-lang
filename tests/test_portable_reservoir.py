"""Reservoir access, growth, and policy agree on the reference and Node hosts."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from utf.thirsty_lang.module_system import BUILTINS
from utf.thirsty_lang.sequences import MAX_SEQUENCE_RESULT_UNITS

from .test_function_effect_bounds import compile_program, run_both


def test_reservoir_namespace_keeps_aliases_and_writable_contracts(tmp_path):
    source = """import "thirst::reservoir" as r
drink items: Any = [7]
drink typed: Reservoir[Int] = items
drink same = r.flood(items, 8)
pour r.push(same, 9)
pour r.size(typed)
pour r.get(typed, 0)
pour r.get(typed, -1)
pour r.get(typed, 18446744073709551616)
spillage { r.get(typed, true); pour "unexpected" }
error { pour "index refused" }
spillage { r.flood(same, "bad"); pour "unexpected" }
error { pour "type refused" }
pour r.pop(typed)
pour r.size(same)
pour r.pop([])
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="3\n3\n7\nNone\nNone\nindex refused\ntype refused\n9\n2\nNone\n",
    )


def test_reservoir_growth_shares_capacity_and_releases_a_slot_on_pop(tmp_path):
    source = f"""import "thirst::reservoir" as r
drink items = [1] * {MAX_SEQUENCE_RESULT_UNITS - 1}
pour push(items, 5)
spillage {{ push(items, 6); pour "unexpected" }} error {{ pour "builtin refused" }}
spillage {{ r.push(items, 6); pour "unexpected" }} error {{ pour "push refused" }}
spillage {{ r.flood(items, 6); pour "unexpected" }} error {{ pour "flood refused" }}
pour r.size(items)
pour r.pop(items)
drink same = r.flood(items, 8)
pour r.pop(same)
pour r.size(items)
"""
    limit = MAX_SEQUENCE_RESULT_UNITS
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output=(
            f"{limit}\nbuiltin refused\npush refused\nflood refused\n"
            f"{limit}\n5\n8\n{limit - 1}\n"
        ),
    )


def test_reservoir_import_in_a_source_dependency(tmp_path):
    (tmp_path / "queue.thirsty").write_text(
        'import "thirst::reservoir" as r\n'
        "glass append(items: Any, value: Int) -> Any { return r.flood(items, value) }\n",
        encoding="utf-8",
    )
    source = """import "queue.thirsty" as queue
drink items = [3]
drink same = queue.append(items, 5)
pour size(same)
pour items[1]
"""
    run_both(tmp_path, *compile_program(tmp_path, source), output="2\n5\n")


def test_reservoir_import_requires_policy_admission(tmp_path):
    source = 'import "thirst::reservoir" as r\npour r.size([1])\n'
    policy = """when action == "import" and target == "thirst::reservoir" => DENY
when action == "write" and target == "stdout" => ALLOW
when true => DENY
"""
    run_both(tmp_path, *compile_program(tmp_path, source, policy), code=2, output="")


def test_reference_concurrent_pushes_can_claim_only_one_remaining_slot():
    items = [0] * (MAX_SEQUENCE_RESULT_UNITS - 1)
    ready = Barrier(2, timeout=10)

    def attempt(value):
        ready.wait()
        try:
            return BUILTINS["push"](items, value)
        except ValueError as error:
            assert str(error) == "Sequence resource limit exceeded"
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(attempt, value) for value in (7, 8)]
        results = [future.result(timeout=10) for future in pending]
    assert results.count(None) == 1
    assert results.count(MAX_SEQUENCE_RESULT_UNITS) == 1
    assert len(items) == MAX_SEQUENCE_RESULT_UNITS
    assert items[-1] in (7, 8)
