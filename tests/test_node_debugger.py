"""Exercise source controls on the installed governed Node host."""

import subprocess
import sys

from .test_governed_stdin import DENY, READ, WRITE, assert_result
from .test_js_source_modules import build, policy_file, write
from .test_js_source_modules import project as _node_project

project = _node_project


def invoke_debug(compiled, policy, commands, **input_stream):
    return subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "utf.thirsty_lang.cli",
            "run-js",
            str(compiled),
            "--policy",
            str(policy),
            "--authority",
            "debug-fixture",
            "--timeout-seconds",
            "120",
            "--debug-commands",
            str(commands),
        ],
        cwd=compiled.parent,
        capture_output=True,
        timeout=150,
        **input_stream,
    )


def test_node_debugger_breaks_and_steps_in_dependency(project):
    library = write(
        project / "nested" / "report.thirsty",
        "glass total(value: Int) -> Int {\n    drink answer = value + 1\n    return answer\n}\n",
    )
    source = write(
        project / "entry.thirsty",
        'import "nested/report.thirsty" as report\npour report.total(7)\n',
    )
    policy = policy_file(project, library)
    compiled = build(project, source, policy)
    before = compiled.read_bytes()
    commands = write(
        project / "commands.txt",
        "break nested/report.thirsty:2\ncontinue\nwhere\nstep\ncontinue\n",
    )
    result = invoke_debug(compiled, policy, commands)
    assert_result(result, 0, b"8\n")
    assert [
        line
        for line in result.stderr.decode().splitlines()
        if line.startswith("Paused at")
    ] == [
        'Paused at "entry.thirsty":1:1',
        'Paused at "nested/report.thirsty":2:5',
        'Paused at "nested/report.thirsty":3:5',
    ]
    assert compiled.read_bytes() == before


def test_node_debugger_input_is_separate(project):
    source = write(
        project / "entry.thirsty", 'drink mut line = ""\nsip line\npour line\n'
    )
    policy = write(project / "policy.tarl", READ + WRITE + DENY)
    compiled = build(project, source, policy)
    commands = write(project / "commands.txt", "break 3\ncontinue\ncontinue\n")
    result = invoke_debug(compiled, policy, commands, input=b"quit\n")
    assert_result(result, 0, b"quit\n")
    assert b'Paused at "entry.thirsty":3:1' in result.stderr


def test_node_debugger_quit_suppresses_guest_cleanup(project):
    source = write(
        project / "entry.thirsty",
        'cleanup {\n    pour "body"\n} finally { pour "cleanup" }\n',
    )
    policy = write(project / "policy.tarl", WRITE + DENY)
    compiled = build(project, source, policy)
    commands = write(project / "commands.txt", "break 2\ncontinue\nquit\n")
    result = invoke_debug(compiled, policy, commands)
    assert_result(result, 1, b"")
    assert b"execution stopped: cancelled" in result.stderr
    assert b'Paused at "entry.thirsty":2:5' in result.stderr


def test_node_debugger_continue_preserves_policy_denial(project):
    source = write(project / "entry.thirsty", 'pour "denied"\n')
    policy = write(project / "policy.tarl", DENY)
    compiled = build(project, source, policy)
    commands = write(project / "commands.txt", "continue\n")
    result = invoke_debug(compiled, policy, commands)
    assert_result(result, 2, b"")
    assert b"governance denied" in result.stderr.lower()


def test_node_debugger_reads_file_lines_after_continue(project):
    (project / "events.txt").write_bytes(b"a\nb\n")
    source = write(
        project / "entry.thirsty",
        'import "thirst::file_lines" as files\n'
        'for line in files.read("events.txt", 3) {\n    pour line\n}\n',
    )
    policy = write(
        project / "policy.tarl",
        'when action == "import" and target == "thirst::file_lines" => ALLOW\n'
        'when action == "read" and target == "thirst::file_lines.read:events.txt" => ALLOW\n'
        + WRITE
        + DENY,
    )
    compiled = build(project, source, policy)
    before = compiled.read_bytes()
    commands = write(project / "commands.txt", "break 2\ncontinue\ncontinue\n")
    result = invoke_debug(compiled, policy, commands)
    assert_result(result, 0, b"a\nb\n")
    assert b'Paused at "entry.thirsty":2:1' in result.stderr
    assert compiled.read_bytes() == before
