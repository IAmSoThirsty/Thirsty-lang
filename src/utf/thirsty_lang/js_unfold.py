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
      yield result[0];
    }
  }
"""
UNFOLD_DISPLAY = "  if (nominal.tag === __unfoldTag) return 'Unfold()';\n"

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
