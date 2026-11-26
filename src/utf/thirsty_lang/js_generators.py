"""Node cursors for replayable governed generator bodies."""

GENERATOR_ITERATION = """  const open = __generators.get(value);
  if (open) {
    const pull = __call(open, [], loc);
    while (true) {
      const result = __call(pull, [], loc);
      if (result.done) return;
/*__GENERATOR_ITEM_CHECK__*/      yield result.value;
    }
  }
"""

GENERATOR_ITEM_CHECK = """      const contract = __contracts.get(value);
      if (contract) __bindValues([[result.value, contract[1]]], loc);
"""

GENERATOR_RUNTIME = """
const __generators = new WeakMap();
function __makeGenerator(factory) {
  const value = Object.freeze(Object.create(null));
  const open = __captureMode(() => {
    const cursor = factory();
    return __captureMode(() => cursor.next());
  });
  __generators.set(value, open);
  __nominalValues.set(value, {name: 'Unfold', tag: __unfoldTag});
  return value;
}
"""
