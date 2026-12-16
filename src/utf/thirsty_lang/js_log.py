"""Governed Node log records. Derive the policy target from the bytes to publish."""

import json

MODULE = "thirst::log"
_PREFIXES = {name: f"[{name.upper()}] " for name in ("info", "warn", "error", "debug")}


def record_target(method: object, text: object) -> tuple[str, str]:
    """Return a safe diagnostic label and the reference host's exact write target."""
    if type(method) is not str or method not in _PREFIXES or type(text) is not str:
        raise ValueError("Invalid log record")
    prefix = _PREFIXES[method]
    if not text.startswith(prefix):
        raise ValueError("Log level mismatch")
    text.encode("utf-8")
    message = text[len(prefix) :]
    label = f"{MODULE}.{method}"
    return label, f"{label}:{message}" if message else label


RUNTIME = r"""
__stdlib.set('thirst::log', () => new Map(Object.entries(/*__PREFIXES__*/).map(
  ([method, prefix]) => [method, __stdlibFunction(value => {
    if (__pure) throw new Error('Output effects are not allowed in a pure module');
    const message = typeof value === 'string' ? value : __stdoutText(value);
    const record = {log: method, text: prefix + message};
    __broker('check-write', record);
    __broker('write', record);
    return null;
  }, 1)]
)));
""".replace("/*__PREFIXES__*/", json.dumps(_PREFIXES))
