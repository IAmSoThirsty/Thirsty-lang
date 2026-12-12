"""Ordinary runtime errors identify the failing guest expression on both hosts."""

from utf.thirsty_lang.source_diagnostics import previous_location_projection

from .test_governed_stdin import DENY, READ, invoke
from .test_js_source_modules import (  # noqa: F401
    build,
    launch,
    policy_file,
    project,
    write,
)


def test_uncaught_error_identifies_nested_function_origin(project):  # noqa: F811
    entry = write(
        project / "report.thirsty",
        """glass read_row(divisor: Int) -> Float {
    return 10 / divisor
}
drink failed = (glass(divisor) { return read_row(divisor) })(0)
""",
    )
    policy = write(project / "allow.tarl", "when true => ALLOW\n")
    artifact = build(project, entry, policy)

    for verb, source in (("run", entry), ("run-js", artifact)):
        outcome = launch(
            project,
            verb,
            source,
            "--policy",
            policy,
            "--authority",
            "tester",
            code=1,
            output="",
            error="division by zero",
        )
        assert outcome.stderr.splitlines()[-1] == '  at "report.thirsty":2:12'
        assert str(project) not in outcome.stderr
    traced = launch(
        project,
        "run",
        entry,
        "--policy",
        policy,
        "--authority",
        "tester",
        "--trace",
        code=1,
        output="",
        error="division by zero",
    )
    assert traced.stderr.count('at "report.thirsty":2:12') == 1
    assert "Traceback" in traced.stderr


def test_locations_follow_dependencies_and_recovery(project):  # noqa: F811
    module = write(
        project / "table" / "report.thirsty",
        """glass failure(divisor: Int) -> Float {
    return 10 / divisor
}
""",
    )
    entry = write(
        project / "report.thirsty",
        """import "table/report.thirsty" as table
spillage { 1 / 0 } error { pour "recovered" }
table.failure(0)
""",
    )
    policy = policy_file(project, module)
    artifact = build(project, entry, policy)
    for verb, source in (("run", entry), ("run-js", artifact)):
        outcome = launch(
            project,
            verb,
            source,
            "--policy",
            policy,
            "--authority",
            "tester",
            code=1,
            output="recovered\n",
            error="division by zero",
        )
        assert outcome.stderr.splitlines()[-1] == '  at "table/report.thirsty":2:12'
        assert "recovered" not in outcome.stderr


def test_stdin_handoff_keeps_location_and_governance_denial(project):  # noqa: F811
    entry = write(
        project / "input.thirsty",
        'drink mut value = ""\nsip value\ndrink failed = length(value) / 0\n',
    )
    policy = write(project / "allowed.tarl", READ + DENY)
    artifact = build(project, entry, policy)

    for verb, source in (("run", entry), ("run-js", artifact)):
        outcome = invoke(verb, source, policy, input=b"private value\n")
        assert outcome.returncode == 1
        assert outcome.stdout == b""
        assert outcome.stderr.decode().splitlines()[-1] == '  at "input.thirsty":3:16'
        assert b"private value" not in outcome.stderr
    denied_policy = write(project / "denied.tarl", DENY)
    build(project, entry, denied_policy)
    for verb, source in (("run", entry), ("run-js", artifact)):
        outcome = invoke(verb, source, denied_policy, input=b"private value\n")
        assert outcome.returncode == 2
        assert b"governance denied" in outcome.stderr.lower()
        assert b'  at "input.thirsty"' not in outcome.stderr
        assert outcome.stdout == b""


def test_node_verifies_old_artifacts_and_rejects_modified_locations(project):  # noqa: F811
    entry = write(project / "message.thirsty", 'pour "complete"\n')
    policy = write(project / "allow.tarl", "when true => ALLOW\n")
    artifact = build(project, entry, policy)
    options = ("run-js", artifact, "--policy", policy, "--authority", "tester")
    current = artifact.read_text(encoding="utf-8")
    previous = previous_location_projection(current)
    assert previous != current
    artifact.write_bytes(previous.encode("utf-8"))
    launch(project, *options, output="complete\n")
    changed = current.replace("<source>", "<wrong>")
    assert changed != current
    artifact.write_bytes(changed.encode("utf-8"))
    launch(project, *options, code=1, output="", error="does not match its source")
