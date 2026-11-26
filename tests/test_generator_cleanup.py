"""Both hosts dispose of suspended cleanup under live authority."""

import pytest

from .test_function_effect_bounds import compile_program, run_both
from .test_js_source_modules import launch

ENV = 'import "thirst::env" as env\n'
DENY_ENV = (
    'when action == "import" and target == "thirst::env" => ALLOW\n'
    'when action == "write" and target == "stdout" => ALLOW\n'
    "when true => DENY\n"
)


def test_break_and_return_unwind_entered_finalizers_in_order(tmp_path):
    source = """glass* inner() -> Unfold[Int] {
    cleanup { yield 4; pour "resumed inner" }
    finally { pour "close inner" }
}
glass* outer() -> Unfold[Int] {
    cleanup {
        for item in inner() { yield item; pour "resumed outer" }
    } finally {
        for flag in [true] { pour "close outer"; break }
    }
}
glass take_first() -> Int {
    for item in outer() { return item }
    return 0
}
for item in outer() { pour item; break }
pour "between"
pour take_first()
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="4\nclose inner\nclose outer\nbetween\nclose inner\nclose outer\n4\n",
    )


def test_continue_preserves_traversal_and_exhaustion_finalizes_once(tmp_path):
    source = """glass* values(fail: Bool) -> Unfold[Int] {
    cleanup {
        yield 1
        yield 2
        thirsty (fail) { throw "generator error" }
    } finally { pour "closed" }
}
for item in values(false) { thirsty (item == 1) { continue } pour item }
spillage { for item in values(true) { pour item } }
error (failure) { pour failure }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="2\nclosed\n1\n2\nclosed\ngenerator error\n",
    )


def test_ordinary_consumer_error_survives_ordinary_disposal_error(tmp_path):
    source = """glass* one() -> Unfold[Int] {
    cleanup { yield 1 }
    finally { pour "close"; throw "cleanup error" }
}
spillage { for value in one() { throw "consumer error" } }
error (failure) { pour failure }
spillage { for value in one() { break } }
error (failure) { pour failure }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="close\nconsumer error\nclose\ncleanup error\n",
    )


def test_nested_close_error_cannot_restart_the_discarded_body(tmp_path):
    source = """glass* inner() -> Unfold[Int] {
    cleanup { yield 1 } finally { throw "inner close error" }
}
glass* values() -> Unfold[Int] {
    cleanup {
        spillage { for item in inner() { yield item } }
        error { pour "unexpected body recovery" }
        pour "unexpected resume"
    } finally {
        spillage { throw "ordinary finalizer error" }
        error { pour "finalizer recovered" }
        pour "outer closed"
    }
}
spillage { for item in values() { break } }
error (failure) { pour failure }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="finalizer recovered\nouter closed\ninner close error\n",
    )


def test_both_comprehensions_close_after_ordinary_failure(tmp_path):
    source = """glass* values() -> Unfold[Int] {
    cleanup { yield 1; yield 2; yield 3 } finally { pour "closed" }
}
glass fail(value: Int) { throw "projection" }
spillage { drink items = [fail(item) for item in values()] }
error (failure) { pour failure }
spillage { drink by_key = {"same": item for item in values()} }
error { pour "duplicate refused" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="closed\nprojection\nclosed\nduplicate refused\n",
    )


def test_rejected_typed_item_closes_before_the_consumer_sees_it(tmp_path):
    source = """glass* values(value: Any) -> Unfold[Int] {
    cleanup {
        yield value
        pour "unexpected resume"
    } finally { pour "closed" }
}
spillage { for item in values("wrong") { pour "unexpected delivery" } }
error { pour "type refused" }
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source),
        output="closed\ntype refused\n",
    )


@pytest.mark.parametrize("denial", ["generator", "consumer", "closing", "creator"])
def test_terminal_denial_prevents_further_cleanup_or_recovery(tmp_path, denial):
    denied = 'env.get("THIRSTY_TEST_CLEANUP")'
    if denial == "generator":
        body = f"yield 1; {denied}"
        finalizer = 'pour "unexpected cleanup"'
        consume = "for value in values() { pour value }"
        output = "1\n"
    elif denial == "consumer":
        body = "yield 1"
        finalizer = 'pour "unexpected cleanup"'
        consume = f"for value in values() {{ {denied} }}"
        output = ""
    elif denial == "closing":
        body = 'yield 1; pour "unexpected resume"'
        finalizer = denied
        consume = 'for value in values() { throw "ordinary consumer error" }'
        output = ""
    else:
        body = "yield 1"
        finalizer = 'pour "unexpected cleanup"'
        consume = (
            "glass create() -> Unfold[Int] effects [] { return values() }\n"
            "for value in create() { pour value; break }"
        )
        output = "1\n"
    source = ENV + f"""glass* values() -> Unfold[Int] {{
    cleanup {{ cleanup {{ {body} }} finally {{ {finalizer} }} }}
    finally {{ pour "unexpected outer cleanup" }}
}}
spillage {{ {consume} }} error {{ pour "unexpected recovery" }}
pour "unexpected continuation"
"""
    run_both(
        tmp_path,
        *compile_program(tmp_path, source, DENY_ENV),
        code=2,
        output=output,
        error="governance denied",
    )


@pytest.mark.parametrize("stop", ["consumer", "closing"])
def test_budget_stop_prevents_remaining_finalizers(tmp_path, stop):
    infinite = "refill (true) {}"
    finalizer = infinite if stop == "closing" else 'pour "unexpected cleanup"'
    consume = "break" if stop == "closing" else infinite
    source = f"""glass* values() -> Unfold[Int] {{
    cleanup {{ cleanup {{ yield 7 }} finally {{ {finalizer} }} }}
    finally {{ pour "unexpected outer cleanup" }}
}}
spillage {{ for item in values() {{ pour item; {consume} }} }}
error {{ pour "unexpected recovery" }}
"""
    entry, artifact, policy = compile_program(tmp_path, source)
    for host, program in (("run", entry), ("run-js", artifact)):
        launch(
            tmp_path,
            host,
            program,
            "--policy",
            policy,
            "--authority",
            "tester",
            "--max-steps",
            100,
            code=1,
            error="step limit exceeded",
            output="7\n",
        )
