"""Exercise the reference debugger through the installed run command."""

from .test_governed_stdin import DENY, READ, WRITE, assert_result, invoke
from .test_js_source_modules import policy_file, write


def test_step_into_an_imported_function(tmp_path):
    worker = write(
        tmp_path / "library" / "reports.thirsty",
        "glass total(value: Int) -> Int {\n    drink next = value + 1\n    return next\n}\n",
    )
    source = write(
        tmp_path / "entry.thirsty",
        'import "library/reports.thirsty" as reports\n'
        "drink answer = reports.total(7)\n"
        "pour answer\n",
    )
    policy = policy_file(tmp_path, worker)
    script = write(
        tmp_path / "commands.txt",
        "break library/reports.thirsty:2\ncontinue\nwhere\nstep\nbreaks\n"
        "clear library/reports.thirsty:2\ncontinue\n",
    )
    result = invoke("run", source, policy, "--debug-commands", str(script))
    assert_result(result, 0, b"8\n")
    stderr = result.stderr.decode().splitlines()
    assert stderr[0] == 'Paused at "entry.thirsty":1:1'
    assert 'Paused at "library/reports.thirsty":2:5' in stderr
    assert 'At "library/reports.thirsty":2:5' in stderr
    assert 'Paused at "library/reports.thirsty":3:5' in stderr
    assert 'Cleared breakpoint at "library/reports.thirsty":2' in stderr


def test_debugger_commands_are_separate_from_governed_stdin(tmp_path):
    source = write(
        tmp_path / "entry.thirsty", 'drink mut value = ""\nsip value\npour value\n'
    )
    policy = write(tmp_path / "policy.tarl", READ + WRITE + DENY)
    script = write(tmp_path / "commands.txt", "break 2\ncontinue\nstep\ncontinue\n")
    # The debugger does not interpret guest input that looks like a command.
    result = invoke(
        "run", source, policy, "--debug-commands", str(script), input=b"quit\n"
    )
    assert_result(result, 0, b"quit\n")
    assert b'Paused at "entry.thirsty":2:1' in result.stderr
    assert b'Paused at "entry.thirsty":3:1' in result.stderr


def test_quit_inside_cleanup_stops_handlers_and_finalizers(tmp_path):
    source = write(
        tmp_path / "entry.thirsty",
        'spillage {\n    cleanup {\n        pour "body"\n'
        '    } finally { pour "cleanup" }\n} error { pour "handled" }\n'
        'pour "after"\n',
    )
    script = write(tmp_path / "commands.txt", "break 3\ncontinue\nquit\n")
    policy = write(tmp_path / "policy.tarl", WRITE + DENY)
    result = invoke("run", source, policy, "--debug-commands", str(script))
    assert_result(result, 1, b"")
    assert b'Paused at "entry.thirsty":3:9' in result.stderr
    assert b"execution stopped: cancelled" in result.stderr


def test_command_eof_cancels_at_a_breakpoint_without_a_guest_effect(tmp_path):
    source = write(tmp_path / "entry.thirsty", 'pour "never printed"\n')
    script = write(tmp_path / "commands.txt", "# no command to resume this run\n")
    policy = write(tmp_path / "policy.tarl", WRITE + DENY)
    result = invoke("run", source, policy, "--debug-commands", str(script))
    assert_result(result, 1, b"")
    assert b"Debugger command stream ended" in result.stderr
    assert b"execution stopped: cancelled" in result.stderr


def test_continuing_from_a_breakpoint_does_not_admit_a_denied_effect(tmp_path):
    source = write(tmp_path / "entry.thirsty", 'pour "denied"\n')
    policy = write(tmp_path / "policy.tarl", DENY)
    script = write(tmp_path / "commands.txt", "continue\n")
    result = invoke("run", source, policy, "--debug-commands", str(script))
    assert_result(result, 2, b"")
    assert b'Paused at "entry.thirsty":1:1' in result.stderr
    assert b"governance denied" in result.stderr.lower()


def test_debugger_requires_a_non_shield_module(tmp_path):
    source = write(
        tmp_path / "entry.thirsty", 'module entry: governed\nshield { pour "no" }\n'
    )
    script = write(tmp_path / "commands.txt", "continue\n")
    policy = write(tmp_path / "policy.tarl", WRITE + DENY)
    result = invoke("run", source, policy, "--debug-commands", str(script))
    assert_result(result, 1, b"")
    assert b"source debugger requires a non-shield module" in result.stderr


def test_invalid_utf8_command_file_stops_before_the_run(tmp_path):
    source = write(tmp_path / "entry.thirsty", 'pour "never printed"\n')
    script = tmp_path / "commands.txt"
    script.write_bytes(b"continue\n\xff")
    policy = write(tmp_path / "policy.tarl", WRITE + DENY)
    result = invoke("run", source, policy, "--debug-commands", str(script))
    assert_result(result, 1, b"")
    assert b"Debugger commands must be valid UTF-8" in result.stderr


def test_alias_and_suspended_generator_statements_can_pause(tmp_path):
    source = write(
        tmp_path / "entry.thirsty",
        "type Reading = Int\n"
        "glass* measurements() -> Unfold[Reading] {\n"
        "    thirsty (true) {\n"
        "        yield 4\n"
        "    }\n"
        "    yield 5\n"
        "}\n"
        "pour [value for value in measurements()]\n",
    )
    script = write(
        tmp_path / "commands.txt", "break 3\ncontinue\nstep\nstep\ncontinue\n"
    )
    policy = write(tmp_path / "policy.tarl", WRITE + DENY)
    result = invoke("run", source, policy, "--debug-commands", str(script))
    assert_result(result, 0, b"[4, 5]\n")
    assert [
        line
        for line in result.stderr.decode().splitlines()
        if line.startswith("Paused at")
    ] == [
        'Paused at "entry.thirsty":1:1',
        'Paused at "entry.thirsty":3:5',
        'Paused at "entry.thirsty":4:9',
        'Paused at "entry.thirsty":6:5',
    ]
