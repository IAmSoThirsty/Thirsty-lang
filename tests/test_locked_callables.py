"""A retained source callable must still belong to the live project."""

from contextlib import contextmanager

import pytest

from utf.tarl.core import PolicyParser
from utf.tarl.runtime import TarlRuntime
from utf.thirsty_lang.interpreter import GovernanceViolation, Interpreter
from utf.thirsty_lang.lexer import Lexer
from utf.thirsty_lang.module_system import LockedImports, ModuleCache, resolve_import
from utf.thirsty_lang.package_manager import create_thirsty_lock
from utf.thirsty_lang.parser import Parser


def run(host, source):
    lexer = Lexer(source)
    parser = Parser(lexer.lex())
    program = parser.parse()
    assert not lexer.errors and not parser.errors, (lexer.errors, parser.errors)
    return host.interpret(program)


def lock(root):
    create_thirsty_lock(str(root))
    return LockedImports(str(root))


@contextmanager
def governed(root, context):
    runtime = TarlRuntime(
        PolicyParser.parse(
            'when action == "import" => ALLOW\n'
            'when action == "write" => ALLOW\nwhen true => DENY'
        )
    )
    try:
        with Interpreter() as host:
            host.source_directory = root
            host.attach_tarl(runtime).set_authority("operator").set_locked(context)
            yield host
    finally:
        runtime.shutdown()


def test_replacement_refuses_old_function_and_restores_caller(tmp_path, capsys):
    path = tmp_path / "lib.thirsty"
    path.write_bytes(b'glass answer() { pour "old"; return 17 }\r\n')
    original = lock(tmp_path)
    with governed(tmp_path, original) as host:
        host.set_path_guard([str(tmp_path)])
        run(host, 'import "lib.thirsty" as lib\ndrink saved = lib.answer')
        host.set_locked(LockedImports(str(tmp_path)))
        assert run(host, "saved()") == 17
        assert capsys.readouterr().out == "old\n"
        path.write_bytes(b"glass answer() { return 18 }\n")
        host.set_locked(lock(tmp_path))
        with pytest.raises(GovernanceViolation, match="defining source"):
            run(host, "saved()")
        assert capsys.readouterr().out == ""
        assert run(host, 'import "lib.thirsty" as fresh\nfresh.answer()') == 18
        assert run(host, "6 * 7") == 42


def test_identical_lock_in_different_root_cannot_reuse_callback(tmp_path, capsys):
    left, right = tmp_path / "left", tmp_path / "right"
    for project in (left, right):
        project.mkdir()
        (project / "lib.thirsty").write_bytes(
            b"glass show(n: Int) { pour n; return n }\n"
        )
    first, second = lock(left), lock(right)
    assert first.fingerprint == second.fingerprint
    with governed(left, first) as owner, governed(right, second) as caller:
        saved = run(owner, 'import "lib.thirsty" as lib\nlib.show')
        caller.env.define("saved", saved)
        for source in (
            "saved(1)",
            "cascade saved(2)",
            "3 | saved",
            "4 -> saved",
            "spillage { saved(5) } error { pour 6 }",
        ):
            with pytest.raises(GovernanceViolation, match="defining source"):
                run(caller, source)
        assert capsys.readouterr().out == ""
        caller.set_locked(LockedImports(str(left)))
        assert run(caller, "cascade saved(5)") == 5
        assert capsys.readouterr().out == "5\n"
        owner.set_locked(None)
        with pytest.raises(GovernanceViolation, match="withdrawn"):
            run(caller, "saved(6)")
        assert capsys.readouterr().out == ""


def test_each_provider_remains_required_when_the_lock_is_shared(tmp_path):
    (tmp_path / "lib.thirsty").write_bytes(b"glass answer() { return 42 }\n")
    shared = lock(tmp_path)
    with governed(tmp_path, shared) as owner, governed(tmp_path, shared) as caller:
        loader = run(
            owner,
            'glass load() { import "lib.thirsty" as lib\nreturn lib.answer }\nload',
        )
        caller.env.define("loader", loader)
        saved = run(caller, "loader()")
        assert saved() == 42
        caller.set_locked(None)
        with pytest.raises(GovernanceViolation, match="withdrawn"):
            saved()
        caller.set_locked(LockedImports(str(tmp_path)))
        assert saved() == 42


def test_unlocked_callback_cannot_obtain_provenance_retroactively(tmp_path):
    (tmp_path / "lib.thirsty").write_bytes(b"glass fetch_value() { return 42 }\n")
    with governed(tmp_path, None) as host:
        saved = run(host, 'import "lib.thirsty" as lib\nlib.fetch_value')
        assert saved() == 42
        host.set_locked(lock(tmp_path))
        with pytest.raises(GovernanceViolation, match="defining source"):
            saved()
        assert run(host, 'import "lib.thirsty" as fresh\nfresh.fetch_value()') == 42


def test_retained_method_closure_and_suspended_generator_follow_lock(tmp_path):
    (tmp_path / "lib.thirsty").write_bytes(
        b"fountain Meter { glass read(self) -> Int { return 42 } }\n"
        b"drink meter = Meter()\n"
        b"glass make() { glass inner() { return 42 }\nreturn inner }\n"
        b"glass* values() -> Unfold[Int] { yield 1; yield 2 }\n"
    )
    with governed(tmp_path, lock(tmp_path)) as host:
        run(host, 'import "lib.thirsty" as lib')
        read = run(host, "lib.meter.read")
        inner = run(host, "lib.make()")
        cursor = iter(run(host, "lib.values()"))
        assert (read(), inner(), next(cursor)) == (42, 42, 1)
        host.set_locked(None)
        for call in (read, inner, cursor.__next__):
            with pytest.raises(GovernanceViolation, match="withdrawn"):
                call()


def test_changed_dependency_invalidates_even_unchanged_outer_source(tmp_path):
    child = tmp_path / "child.thirsty"
    child.write_bytes(b"drink value = 42\n")
    (tmp_path / "lib.thirsty").write_bytes(
        b'import "child.thirsty" as child\nglass fetch_value() { return child.value }\n'
    )
    with governed(tmp_path, lock(tmp_path)) as host:
        saved = run(host, 'import "lib.thirsty" as lib\nlib.fetch_value')
        assert saved() == 42
        child.write_bytes(b"drink value = 43\n")
        host.set_locked(lock(tmp_path))
        with pytest.raises(GovernanceViolation, match="defining source"):
            saved()


def test_in_place_dependency_edit_cannot_reuse_cached_fingerprint(tmp_path):
    child = tmp_path / "child.thirsty"
    child.write_bytes(b"drink value = 42\n")
    (tmp_path / "lib.thirsty").write_bytes(
        b'import "child.thirsty" as child\nglass answer() { return child.value }\n'
    )
    current = lock(tmp_path)
    with governed(tmp_path, current) as host:
        saved = run(host, 'import "lib.thirsty" as lib\nlib.answer')
        assert saved() == 42
        original = current.fingerprint
        current.lock["sources"]["child.thirsty"] = "sha256-" + "0" * 64
        assert current.fingerprint == original
        with pytest.raises(GovernanceViolation, match="inventory"):
            saved()
        host.set_locked(LockedImports(str(tmp_path)))
        assert saved() == 42


def test_lock_withdrawal_inside_body_blocks_next_effect(tmp_path, capsys):
    (tmp_path / "lib.thirsty").write_bytes(
        b'glass deliver(before: Any) { before(); pour "must stay private" }\n'
    )
    with governed(tmp_path, lock(tmp_path)) as owner:
        deliver = run(owner, 'import "lib.thirsty" as lib\nlib.deliver')

        def withdraw():
            owner.set_locked(None)

        with pytest.raises(GovernanceViolation, match="withdrawn"):
            deliver(withdraw)
        assert owner.locked_imports is None
        assert capsys.readouterr().out == ""


def test_standalone_resolver_retains_runtime_and_source_identity(tmp_path, monkeypatch):
    path = tmp_path / "lib.thirsty"
    path.write_bytes(b"glass fetch_value() { return 42 }\n")
    original = lock(tmp_path)
    monkeypatch.chdir(tmp_path)
    try:
        saved = resolve_import(str(path), locked=True)["fetch_value"]
        with governed(tmp_path, original) as caller:
            caller.env.define("saved", saved)
            assert run(caller, "saved()") == 42
            original.lock["runtime_integrity"] = "sha256-" + "0" * 64
            with pytest.raises(GovernanceViolation, match="defining source"):
                run(caller, "saved()")
            replacement = LockedImports(str(tmp_path))
            caller.set_locked(replacement)
            replacement.lock["sources"]["lib.thirsty"] = "sha256-" + "1" * 64
            with pytest.raises(GovernanceViolation, match="defining source"):
                run(caller, "saved()")
    finally:
        ModuleCache.pop(str(path), None)
