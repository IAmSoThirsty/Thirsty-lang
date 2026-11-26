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
    + "() => new Map([['unfold', __stdlibFunction(__makeUnfold, 2)]]));\n"
)
