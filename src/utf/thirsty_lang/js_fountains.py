"""Private receiver records and bound dispatch for governed Node fountains."""

FOUNTAIN_MEMBER = """  if (nominal?.kind === 'fountain') {
    if (nominal.record.has(name)) return nominal.record.get(name);
    return __fountainMethod(nominal, name, loc);
  }
"""
FOUNTAIN_DISPLAY = """  if (nominal.kind === 'fountain') return '<' + nominal.name + ' fountain>';
"""
FOUNTAIN_EQUALITY = """  if (left.kind === 'fountain') return false;
"""


def fountain_runtime(*, callables: bool) -> str:
    return _RUNTIME.replace(
        "/*__FOUNTAIN_CALLABLE_SIGNATURE__*/",
        "  __callableSignatures.set(bound, __callableSignatures.get(method));\n"
        if callables
        else "",
    )


_RUNTIME = """function __newFountain(name, tag, fields, loc) {
  const schema = new Map();
  const record = new Map();
  for (const [key, contract] of fields) {
    __step(loc);
    schema.set(key, contract);
    record.set(key, null);
  }
  const value = Object.freeze(Object.create(null));
  __nominalValues.set(value, {kind: 'fountain', name, tag, schema, record, methods: new Map()});
  return value;
}
function __addFountainMethod(value, name, method, loc) {
  __step(loc);
  __nominalValues.get(value).methods.set(name, method);
}
function __fountainMethod(nominal, name, loc) {
  const method = nominal.methods.get(name);
  if (!method) throw new Error(loc + ': ' + nominal.name + ' has no member ' + name);
  const bound = (...args) => method(...args);
  // The instance's construction scope and the method bound are already on
  // the method. A property read does not grant or impose new authority.
  const mode = __moduleModes.get(method);
  if (mode) __moduleModes.set(bound, mode);
  __callParameters.set(bound, __callParameters.get(method));
/*__FOUNTAIN_CALLABLE_SIGNATURE__*/  return bound;
}
"""
