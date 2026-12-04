"""Node cursors for replayable governed generator bodies."""

GENERATOR_ITERATION = """  const open = __generators.get(value);
  if (open) {
    const cursor = __call(open, [], loc);
    try {
      while (true) {
        const result = __call(cursor.pull, [], loc);
        if (result.done) return;
/*__GENERATOR_ITEM_CHECK__*/        yield result.value;
      }
    } finally {
      if (!cursor.closed && !__terminalError) __call(cursor.close, [], loc);
    }
  }
"""

GENERATOR_ITEM_CHECK = """        const contract = __contracts.get(value);
        if (contract) __bindValues([[result.value, contract[1]]], loc);
"""

GENERATOR_TERMINAL_HOOKS = {
    "/*__GENERATOR_RECORD_TERMINAL__*/": "  __terminalError ??= error;\n",
    "/*__GENERATOR_IS_TERMINAL__*/": "  if (__terminalError) return true;\n",
    "/*__GENERATOR_REQUIRE_LIVE__*/": "  if (__terminalError) throw __terminalError;\n",
}

GENERATOR_RUNTIME = """
// IteratorClose preserves a consumer throw even if a finalizer then fails.
// Retain the first terminal failure so guest recovery cannot swallow it.
let __terminalError = null;
const __generators = new WeakMap();
function __makeGenerator(factory) {
  const value = Object.freeze(Object.create(null));
  const open = __captureMode(() => {
    const cursor = {closed: false, closing: false};
    const body = factory(cursor);
    cursor.pull = __captureMode(() => {
      try {
        const result = body.next();
        cursor.closed = result.done;
        return result;
      } catch (error) {
        cursor.closed = true;
        throw error;
      }
    });
    cursor.close = __captureMode(() => {
      cursor.closing = true;
      cursor.closed = true;
      if (!body.return().done) __failTerminal('A generator cannot yield while closing');
    });
    return cursor;
  });
  __generators.set(value, open);
  __nominalValues.set(value, {name: 'Unfold', tag: __unfoldTag});
  return value;
}
"""
