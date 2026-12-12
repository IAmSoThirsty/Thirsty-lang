"""Run the packaged permission report under the supplied policy on both hosts."""

import json
from pathlib import Path

import utf

from .test_function_effect_bounds import compile_program
from .test_governed_stdin import HOSTS, WRITE, assert_result, invoke

EXAMPLE = Path(utf.__file__).parent / "examples" / "permission_report"


def build_example(tmp_path, *, publish):
    source = (EXAMPLE / "main.thirsty").read_text(encoding="utf-8")
    policy = (EXAMPLE / "policy.tarl").read_text(encoding="utf-8")
    assert policy.count(WRITE) == 1
    return compile_program(
        tmp_path, source, policy if publish else policy.replace(WRITE, "")
    )


def test_report_validates_the_complete_input_before_publishing(tmp_path):
    path, artifact, policy = build_example(tmp_path, publish=True)
    example = (EXAMPLE / "events.json").read_bytes()
    invalid = b'{"declared":[],"observed":["read inbox",42]}\n'
    for host, entry in zip(HOSTS, (path, artifact), strict=True):
        result = invoke(host, entry, policy, input=example)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == {
            "events": 3,
            "distinct": 2,
            "used": ["read inbox"],
            "unused": ["write stdout"],
            "undeclared": ["write audit"],
        }
        assert_result(invoke(host, entry, policy, input=invalid), 1, b"")


def test_report_input_cannot_grant_stdout(tmp_path):
    path, artifact, policy = build_example(tmp_path, publish=False)
    example = (EXAMPLE / "events.json").read_bytes()
    for host, entry in zip(HOSTS, (path, artifact), strict=True):
        result = invoke(host, entry, policy, input=example)
        assert_result(result, 2, b"")
        assert b"governance denied" in result.stderr.lower()
