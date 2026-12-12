"""Lazy guest producers for governed Node artifacts using thirst::iter."""

import json

from utf.thirsty_lang.unfold_value import UNFOLD_MODULE

UNFOLD_TAG = "Unfold@stdlib"
UNFOLD_ITERATION = """  const unfold = __unfolds.get(value);
  if (unfold) {
    let [state, advance] = unfold;
    while (true) {
      const result = __call(advance, [state], loc);
      if (result === null) return;
      if (!Array.isArray(result) || result.length !== 2) {
        throw new TypeError(loc + ': unfold step must return [item, next_state] or none');
      }
      state = result[1];
/*__UNFOLD_ITEM_CHECK__*/      yield result[0];
    }
  }
"""
UNFOLD_DISPLAY = "  if (nominal.tag === __unfoldTag) return 'Unfold()';\n"
UNFOLD_ITEM_CHECK = """      const contract = __contracts.get(value);
      if (contract) __bindValues([[result[0], contract[1]]], loc);
"""
UNFOLD_CONTRACT = f"""    if (expected[0] === 'Unfold') {{
      if (__nominalValues.get(value)?.tag !== {json.dumps(UNFOLD_TAG)}) {{
        throw new TypeError(loc + ': typed value requires ' + __contractName(expected));
      }}
      const previous = pending.get(value) || __contracts.get(value);
      pending.set(value, previous ? __refine(previous, expected, loc) : expected);
      return;
    }}
"""
UNFOLD_REFINEMENT = f"""  if (Array.isArray(previous) && Array.isArray(required)) {{
    if (previous[0] === 'Nominal' && previous[1] === {json.dumps(UNFOLD_TAG)} &&
        required[0] === 'Unfold') return required;
    if (required[0] === 'Nominal' && required[1] === {json.dumps(UNFOLD_TAG)} &&
        previous[0] === 'Unfold') return previous;
  }}
"""

UNFOLD_RUNTIME = (
    f"\nconst __unfoldTag = {json.dumps(UNFOLD_TAG)};\n"
    + r"""
const __unfolds = new WeakMap();
function __makeUnfold(start, advance) {
  if (typeof advance !== 'function') throw new TypeError('unfold requires a callable step');
  const value = Object.freeze(Object.create(null));
  const next = __captureMode(state => __call(advance, [state], 'unfold step'));
  __unfolds.set(value, [start, next]);
  __nominalValues.set(value, {name: 'Unfold', tag: __unfoldTag});
  return value;
}
"""
    + f"__stdlib.set({json.dumps(UNFOLD_MODULE)}, "
    + "() => new Map([['unfold', __stdlibFunction(__makeUnfold, 2)]/*__STREAM_OPERATORS__*/]));\n"
)


STREAM_OPERATOR_EXPORTS = r""",
  ['take', __stdlibFunction((source, count) => {
    __requireStream(source);
    if (typeof count !== 'bigint' || count < 0n) {
      throw new TypeError('Stream count must be a nonnegative Int');
    }
    return __makeGenerator(function* () {
      if (count === 0n) return;
      let remaining = count;
      for (const item of __iterate(source, 'stream take')) {
        __step('stream take');
        yield item;
        if (--remaining === 0n) return;
      }
    });
  }, 2)],
  ['map', __stdlibFunction((source, transform) => {
    __requireStream(source);
    if (typeof transform !== 'function') throw new TypeError('Stream map requires a callable');
    return __makeGenerator(function* () {
      for (const item of __iterate(source, 'stream map')) {
        __step('stream map');
        yield __call(transform, [item], 'stream map');
      }
    });
  }, 2)],
  ['filter', __stdlibFunction((source, predicate) => {
    __requireStream(source);
    if (typeof predicate !== 'function') throw new TypeError('Stream filter requires a callable');
    return __makeGenerator(function* () {
      for (const item of __iterate(source, 'stream filter')) {
        __step('stream filter');
        const selected = __call(predicate, [item], 'stream filter');
        if (typeof selected !== 'boolean') throw new TypeError('Stream filter predicate must return Bool');
        if (selected) yield item;
      }
    });
  }, 2)],
"""

STREAM_OPERATOR_RUNTIME = r"""
function __requireStream(value) {
  if (!__unfolds.has(value) && !__generators.has(value)) {
    throw new TypeError('Expected an Unfold stream');
  }
}
"""
