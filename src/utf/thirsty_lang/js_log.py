"""Governed Node log and test records. Derive the policy target from the bytes to publish."""

import json

MODULE = "thirst::log"
TEST_MODULE = "thirst::test"
_REPORT_PREFIXES = {"describe": "\n  ", "it": "    ✓ "}
_PREFIXES = {name: f"[{name.upper()}] " for name in ("info", "warn", "error", "debug")}


def record_target(
    method: object, text: object, *, module: str = MODULE
) -> tuple[str, str]:
    """Return a safe diagnostic label and the reference host's exact write target."""
    if module == MODULE:
        prefixes = _PREFIXES
    elif module == TEST_MODULE:
        prefixes = _REPORT_PREFIXES
    else:
        raise ValueError("Invalid output module")
    if type(method) is not str or method not in prefixes or type(text) is not str:
        raise ValueError("Invalid output record")
    prefix = prefixes[method]
    if not text.startswith(prefix):
        raise ValueError("Output prefix mismatch")
    text.encode("utf-8")
    message = text[len(prefix) :]
    label = f"{module}.{method}"
    return label, f"{label}:{message}" if message else label


_WRITERS = r"""Object.entries(/*__PREFIXES__*/).map(
  ([method, prefix]) => [method, __stdlibFunction(value => {
    if (__pure) throw new Error('Output effects are not allowed in a pure module');
    const message = typeof value === 'string' ? value : __stdoutText(value);
    const record = {/*__FIELD__*/: method, text: prefix + message};
    __broker('check-write', record);
    __broker('write', record);
    return null;
  }, 1)]
)"""


def _writers(field: str, prefixes: dict[str, str]) -> str:
    return _WRITERS.replace("/*__FIELD__*/", field).replace(
        "/*__PREFIXES__*/", json.dumps(prefixes)
    )


RUNTIME = (
    "\n__stdlib.set('thirst::log', () => new Map("
    + _writers("log", _PREFIXES)
    + "));\n"
)

TEST_RUNTIME = r"""
__stdlib.set('thirst::test', () => new Map([
  ['assert_eq', __stdlibFunction((a, b) => {
    if (!__binary('==', a, b)) throw new Error('AssertionError: expected equal values');
    return null;
  }, 2)],
  ['assert_ne', __stdlibFunction((a, b) => {
    if (__binary('==', a, b)) throw new Error('AssertionError: expected different values');
    return null;
  }, 2)],
  ['assert_true', __stdlibFunction(value => {
    if (!__truth(value)) throw new Error('AssertionError: expected a truthy value');
    return null;
  }, 1)],
  ['assert_raises', __stdlibFunction((fn, ...args) => {
    if (typeof fn !== 'function') throw new TypeError('assert_raises expects a callable');
    try {
      __call(fn, args, 'assert_raises callback');
    } catch (error) {
      if (__isTerminal(error)) throw error;
      return null;
    }
    throw new Error('Expected exception but none raised');
  }, 1, Infinity)],
  .../*__REPORTS__*/
]));
""".replace("/*__REPORTS__*/", _writers("report", _REPORT_PREFIXES))
