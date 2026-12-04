"""Bounded Node projection and contract checkpoints for governed calls."""

import json
import math
import re
from typing import Any

from utf.tarl.context import (
    RESERVED_CONTEXT_IDENTIFIERS,
    load_context_json,
    prepare_context,
)
from utf.thirsty_lang.governed_values import (
    MAX_DEPTH,
    MAX_INTEGER_BITS,
    MAX_NODES,
    MAX_UTF8_BYTES,
    NATIVE_MARKER,
    NATIVE_PROFILE,
)
from utf.thirsty_lang.lexer import is_identifier_spelling

MAX_CALL_FIELDS = 5_000


def _validate_native(value: dict[str, Any]) -> None:
    """Validate the shape of native metadata emitted by the trusted Node host."""
    metadata = value[NATIVE_MARKER]
    if type(metadata) is not dict or metadata.get("profile") != NATIVE_PROFILE:
        raise ValueError("Invalid governed native profile")
    kind = metadata.get("kind")
    name = metadata.get("name")
    if type(kind) is not str or not is_identifier_spelling(name):
        raise ValueError("Invalid governed native identity")
    identity = {"profile", "kind", "name"}
    payload = set(value) - {NATIVE_MARKER}
    if kind in {"struct", "enum"}:
        if (
            set(metadata) != identity | {"scope_id", "declaration_id"}
            or type(metadata.get("scope_id")) is not str
            or re.fullmatch("[0-9a-f]{32}", metadata["scope_id"]) is None
            or type(metadata.get("declaration_id")) is not str
            or not metadata["declaration_id"]
        ):
            raise ValueError("Invalid governed native declaration")
        if kind == "struct" and payload == {"fields"} and type(value["fields"]) is dict:
            return
        if kind == "enum" and payload == {"variant"} and type(value["variant"]) is str:
            return
    elif set(metadata) == identity:
        if (
            kind == "range"
            and name == "Range"
            and payload == {"start", "stop", "step"}
            and all(type(value[key]) is int for key in payload)
            and value["step"] != 0
        ):
            return
        if (
            kind == "result"
            and name == "Result"
            and payload == {"variant", "payload"}
            and type(value["variant"]) is str
            and value["variant"] in {"ok", "err"}
        ):
            return
    raise ValueError("Invalid governed native value")


def decode_governed_snapshot(text: str) -> dict[str, Any]:
    """Accept exactly one owned, bounded Node call projection."""
    context = load_context_json(text)
    if type(context) is not dict:
        raise ValueError("Expected a governed context object")
    nodes = 0
    utf8_bytes = 0

    def count_node() -> None:
        nonlocal nodes
        nodes += 1
        if nodes > MAX_NODES:
            raise ValueError("Governed node budget exceeded")

    def count_text(value: str) -> None:
        nonlocal utf8_bytes
        if len(value) > MAX_UTF8_BYTES - utf8_bytes:
            raise ValueError("Governed UTF-8 budget exceeded")
        utf8_bytes += len(value.encode("utf-8"))
        if utf8_bytes > MAX_UTF8_BYTES:
            raise ValueError("Governed UTF-8 budget exceeded")

    def visit(value: Any, depth: int) -> None:
        count_node()
        if depth > MAX_DEPTH:
            raise ValueError("Governed depth budget exceeded")
        if type(value) is str:
            count_text(value)
        elif type(value) is int:
            if value.bit_length() > MAX_INTEGER_BITS:
                raise ValueError("Governed integer budget exceeded")
        elif type(value) is float:
            if not math.isfinite(value):
                raise ValueError("Invalid governed Float")
        elif type(value) is list:
            for item in value:
                visit(item, depth + 1)
        elif type(value) is dict:
            if NATIVE_MARKER in value:
                if depth == 0:
                    raise ValueError("Governed parameters cannot be native metadata")
                _validate_native(value)
            for key, item in value.items():
                count_node()
                count_text(key)
                if key != NATIVE_MARKER and NATIVE_MARKER in key.split("."):
                    raise ValueError("Reserved governed native metadata key")
                visit(item, depth + 1)
        elif value is not None and type(value) is not bool:
            raise ValueError("Unsupported governed context value")

    visit(context, 0)
    prepare_context(context)
    return context


def governed_runtime(call_fields: frozenset[str]) -> str:
    """Embed the exact policy inventory and reference projection bounds."""
    if len(call_fields) > MAX_CALL_FIELDS:
        raise ValueError("Governed parameter inventory exceeds the Node limit")
    return (
        f"\nconst __callPolicyFields = {json.dumps(sorted(call_fields))};\n"
        f"const __governedMarker = {json.dumps(NATIVE_MARKER)};\n"
        f"const __governedProfile = {json.dumps(NATIVE_PROFILE)};\n"
        f"const __governedMaxNodes = {MAX_NODES}, __governedMaxDepth = {MAX_DEPTH};\n"
        f"const __governedMaxUtf8 = {MAX_UTF8_BYTES};\n"
        f"const __governedIntMagnitude = 1n << {MAX_INTEGER_BITS}n;\n"
        f"const __governedReserved = new Set({json.dumps(sorted(RESERVED_CONTEXT_IDENTIFIERS))});\n"
        + _RUNTIME
    )


_RUNTIME = r"""
const __governedScope = require('node:crypto').randomUUID().replace(/-/g, '');
function __governedProjection(values) {
  let nodes = 0, utf8Bytes = 0, dotted = false;
  const active = new Set();
  function node(depth) {
    if (++nodes > __governedMaxNodes || depth > __governedMaxDepth) {
      throw new RangeError('Governed projection exceeds depth or node budget');
    }
    if ((nodes & 63) === 1) __step('governed projection');
  }
  function text(value) {
    if (value.length > __governedMaxUtf8 - utf8Bytes ||
        /[\uD800-\uDFFF]/u.test(value)) {
      throw new RangeError('Governed string exceeds its budget or uses invalid Unicode');
    }
    utf8Bytes += Buffer.byteLength(value, 'utf8');
    if (utf8Bytes > __governedMaxUtf8) throw new RangeError('Governed UTF-8 budget exceeded');
    return JSON.stringify(value);
  }
  function entryKey(key, depth, generated) {
    if (typeof key !== 'string') throw new TypeError('Governed keys must be strings');
    node(depth);
    const encoded = text(key);
    const parts = key.split('.');
    if (parts.some(part => !part || part.startsWith('__tarl_') ||
        (!generated && part === __governedMarker)) ||
        (depth === 0 && (__governedReserved.has(parts[0]) || parts[0].startsWith('source:')))) {
      throw new TypeError('Invalid governed key');
    }
    dotted ||= parts.length > 1;
    return encoded;
  }
  function object(item, depth, generated = false) {
    if (2 * item.size > __governedMaxNodes - nodes) {
      throw new RangeError('Governed object exceeds node budget');
    }
    const keys = [];
    for (const key of item.keys()) keys.push([key, entryKey(key, depth, generated)]);
    keys.sort(([first], [second]) => first < second ? -1 : first > second ? 1 : 0);
    return '{' + keys.map(([key, encoded]) => encoded + ':' + visit(item.get(key), depth + 1)).join(',') + '}';
  }
  function native(kind, name, subject, depth, tag = null) {
    const metadata = new Map([['profile', __governedProfile], ['kind', kind], ['name', name]]);
    if (tag !== null) {
      metadata.set('scope_id', __governedScope);
      metadata.set('declaration_id', tag);
    }
    return object(new Map([[__governedMarker, metadata], ...subject]), depth, true);
  }
  function visit(item, depth) {
    node(depth);
    if (item === null) return 'null';
    if (typeof item === 'boolean') return item ? 'true' : 'false';
    if (typeof item === 'string') return text(item);
    if (typeof item === 'bigint') {
      if (item <= -__governedIntMagnitude || item >= __governedIntMagnitude) {
        throw new RangeError('Governed integer exceeds bit budget');
      }
      return String(item);
    }
    if (typeof item === 'number' && Number.isFinite(item)) {
      if (Object.is(item, -0)) return '-0.0';
      const real = String(item);
      return /[.eE]/.test(real) ? real : real + '.0';
    }

    if (active.has(item)) throw new TypeError('Cyclic governed value');
    active.add(item);
    try {
      if (Array.isArray(item)) {
        if (item.length > __governedMaxNodes - nodes) {
          throw new RangeError('Governed list exceeds node budget');
        }
        return '[' + item.map(value => visit(value, depth + 1)).join(',') + ']';
      }
      if (item instanceof Map) return object(item, depth);
      const result = __resultValues.get(item);
      if (result) {
        return native('result', 'Result', [
          ['variant', result.ok ? 'ok' : 'err'], ['payload', result.payload]
        ], depth);
      }
      const nominal = __nominalValues.get(item);
      if (nominal?.kind === 'range') {
        return native('range', nominal.name, nominal.record, depth);
      }
      if (nominal?.kind === 'enum') {
        return native('enum', nominal.name, [['variant', nominal.variant]], depth, nominal.tag);
      }
      if (nominal?.kind === 'struct') {
        return native('struct', nominal.name, [['fields', nominal.record]], depth, nominal.tag);
      }
      throw new TypeError('Unsupported governed value');
    } finally {
      active.delete(item);
    }
  }
  const value = visit(values, 0);
  return {value, dotted};
}

function __governedSnapshot(values, phase) {
  try {
    return __governedProjection(values);
  } catch (error) {
    if (__isTerminal(error)) throw error;
    __failTerminal('Governance denied: invalid governed ' + phase + ' context', 2);
  }
}

function __governedChecks(values, phase, checks) {
  const {value, dotted} = __governedSnapshot(values, phase);
  // Only this case needs TARL's equivalence/contradiction algorithm before
  // executing guest code. Simple projections have already checked key shape.
  if (dotted) __broker('validate-governed-context', {value});
  for (const [label, evaluate] of checks) {
    let passed;
    try {
      passed = __truth(evaluate());
    } catch (error) {
      if (__isTerminal(error)) throw error;
      __failTerminal('Governance denied: ' + label + ' evaluation failed', 2);
    }
    if (!passed) __failTerminal('Governance denied: ' + label + ' failed', 2);
    if (__governedSnapshot(values, phase).value !== value) {
      __failTerminal('Governance denied: governed ' + phase + ' context changed', 2);
    }
  }
  return value;
}
"""
