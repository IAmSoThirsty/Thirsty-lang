"""The order of standard-library functions is observable through guest dictionaries."""

import json

import pytest

from utf.thirsty_lang.js_stdlib import NODE_MODULES
from utf.thirsty_lang.module_system import STDLIB_MODULES

from .test_js_source_modules import launch
from .test_stdout_budget import ALLOW_STDOUT, DENY, prepare

# Pin the public order independently of both runtime factories. A new effect
# needs an explicit decision about whether it belongs in the Node subset.
EXPORTS = {
    "collections": (
        "map filter reduce sort unique flatten zip dict keys values items has "
        "with_item merge tuple set set_union set_intersection set_difference "
        "bytes encode_utf8 decode_utf8 to_list kind group_by sum"
    ),
    "decimal": "parse from_int to_int divide quantize format sum mean median",
    "statistics": "variance sample_variance stddev sample_stddev",
    "time": (
        "add_days add_months days_between weekday parse_instant format_instant "
        "utc_date now epoch_ms sleep"
    ),
    "timezone": "format_local offset_seconds resolve_local",
    "url": "parse_http encode_component decode_component",
    "dns": "lookup",
    "async_dns": "begin join cancel",
    "async_https": "begin_get begin_post join cancel",
    "tasks": "join ready cancel wait_any wait_all",
    "https": "get post",
    "https_stream": "get",
    "text": "split join replace find starts_with ends_with trim normalize",
    "grapheme": "split count slice",
    "casing": "lower upper",
    "binary": "encode_int decode_int",
    "path": "join dirname basename ext absolute relative",
    "range": "between",
    "reservoir": "size push pop get flood",
    "iter": "unfold take map filter",
    "json": "parse parse_checked stringify get set",
    "csv": "parse stringify",
    "crypto": (
        "sha256 hmac hmac_sha256 verify_hmac sign ed25519_sign public_key verify "
        "ed25519_verify random_bytes uuid4"
    ),
    "sqlite": "connect query execute close query_snapshot",
    "tscgb": "encode decode",
    "fs": (
        "read_file read_bytes write_file write_file_atomic write_bytes_atomic "
        "exists list_dir mkdir remove"
    ),
    "file_chunks": "read",
    "file_lines": "read",
    "env": "get set all",
}
REFERENCE_MODULES = {
    "http": "get post put delete",
    "process": "run exit args pid",
    "test": "assert_eq assert_ne assert_true assert_raises describe it",
    "log": "info warn error debug",
    "net": (
        "tcp_connect tcp_listen tcp_accept tcp_send tcp_receive udp_send "
        "udp_bind udp_receive close"
    ),
    "yaml": "parse dump",
    "toml": "parse dump",
}
REFERENCE_MEMBERS = {
    "time": {"sleep"},
    "sqlite": {"connect", "query", "execute", "close"},
    "fs": {"write_file"},
    "env": {"set", "all"},
}


def imports(*names):
    targets = json.dumps(["thirst::" + name for name in names])
    return f'when action == "import" and target in {targets} => ALLOW\n'


def test_namespace_inventory_and_public_order():
    expected = EXPORTS | REFERENCE_MODULES
    assert set(STDLIB_MODULES) == {"thirst::" + name for name in expected}
    assert len(NODE_MODULES) == len(EXPORTS)
    assert set(NODE_MODULES) == {"thirst::" + name for name in EXPORTS}
    for name, members in expected.items():
        keys = list(STDLIB_MODULES["thirst::" + name]())
        assert keys == members.split(), name
        assert REFERENCE_MEMBERS.get(name, set()).issubset(keys)


@pytest.mark.parametrize("host", ["run", "run-js"])
@pytest.mark.parametrize("group", range(3))
def test_ordered_views_and_display_of_every_import(tmp_path, host, group):
    available = EXPORTS if host == "run-js" else EXPORTS | REFERENCE_MODULES
    # Bound the number of real broker launches per program on slow hosts.
    modules = {"collections": EXPORTS["collections"]}
    modules.update(list(available.items())[group::3])
    source = []
    expected = []
    for i, (name, members) in enumerate(modules.items()):
        alias = f"m{i}"
        source.append(f'import "thirst::{name}" as {alias}')
        # The printed callable label alone cannot distinguish two operations.
        source.extend(
            [
                f"drink keys{i} = m0.keys({alias})",
                f"drink values{i} = m0.values({alias})",
                f"drink pairs{i} = m0.items({alias})",
                f"pour [keys{i}, values{i}, pairs{i}, {alias}]",
                f"pour [values{i} == [{alias}[name] for name in keys{i}], "
                f"pairs{i} == [m0.tuple([name, {alias}[name]]) for name in keys{i}]]",
            ]
        )
        omitted = REFERENCE_MEMBERS.get(name, ()) if host == "run-js" else ()
        keys = [key for key in members.split() if key not in omitted]
        values = ", ".join("<callable>" for _ in keys)
        items = ", ".join(f"({key!r}, <callable>)" for key in keys)
        display = ", ".join(f"{key!r}: <callable>" for key in keys)
        expected.append(f"[{keys!r}, [{values}], [{items}], {{{display}}}]\n")
        expected.append("[True, True]\n")
    args = prepare(
        tmp_path,
        host,
        "\n".join(source) + "\n",
        imports(*modules) + ALLOW_STDOUT + DENY,
    )
    launch(tmp_path, *args, output="".join(expected))


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_dispatch_through_values_and_items_preserves_function_identity(tmp_path, host):
    source = """import "thirst::collections" as c
import "thirst::decimal" as dec
import "thirst::tasks" as tasks
import "thirst::async_dns" as dns
drink funcs = c.values(c)
drink sort_rows = funcs[3]
pour sort_rows([3, 1, 2])
drink pair = c.items(dec)[1]
drink convert = pair[1]
pour pair[0]
pour convert(23)
drink task_ops = c.values(tasks)
drink retire = task_ops[2]
drink pending = dns.begin("localhost")
pour retire(pending)
spillage { tasks.join(pending) } error { pour "retired" }
"""
    policy = (
        imports("collections", "decimal", "tasks", "async_dns")
        + 'when action == "network" and target == "thirst::dns.lookup:localhost." => ALLOW\n'
        + ALLOW_STDOUT
        + DENY
    )
    args = prepare(tmp_path, host, source, policy)
    launch(tmp_path, *args, output="[1, 2, 3]\nfrom_int\n23\nTrue\nretired\n")


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_imports_have_fresh_maps_and_snapshots_keep_their_order(tmp_path, host):
    source = """import "thirst::collections" as c
import "thirst::decimal" as first
drink before = c.keys(first)
first["extra"] = first.parse
import "thirst::decimal" as second
pour before
pour c.keys(first)
pour c.keys(second)
pour c.keys({"b": 2, "a": 1})
"""
    keys = EXPORTS["decimal"].split()
    policy = imports("collections", "decimal") + ALLOW_STDOUT + DENY
    args = prepare(tmp_path, host, source, policy)
    launch(tmp_path, *args, output=f"{keys}\n{keys + ['extra']}\n{keys}\n['b', 'a']\n")


@pytest.mark.parametrize("host", ["run", "run-js"])
@pytest.mark.parametrize(
    ("writer", "payload"),
    [("write_file_atomic", '"private"'), ("write_bytes_atomic", "c.bytes([65])")],
)
def test_copied_export_cannot_bypass_file_policy(tmp_path, host, writer, payload):
    source = f"""import "thirst::collections" as c
import "thirst::fs" as files
drink ops = c.dict(c.items(files))
drink save = ops["{writer}"]
spillage {{ save("forbidden.txt", {payload}) }} error {{ pour "caught" }}
pour "unreachable"
"""
    args = prepare(
        tmp_path, host, source, imports("collections", "fs") + ALLOW_STDOUT + DENY
    )
    launch(tmp_path, *args, code=2, output="", error="denied")
    assert not (tmp_path / "forbidden.txt").exists()


@pytest.mark.parametrize("host", ["run", "run-js"])
def test_import_denial_precedes_namespace_observation(tmp_path, host):
    source = """import "thirst::collections" as c
import "thirst::fs" as files
pour c.keys(files)
"""
    args = prepare(tmp_path, host, source, imports("collections") + ALLOW_STDOUT + DENY)
    launch(tmp_path, *args, code=2, output="", error="denied")
