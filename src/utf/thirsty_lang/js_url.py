"""Private reply handling for portable URL operations."""

import json

from utf.thirsty_lang.url_tools import DECODE_OP, ENCODE_OP, MODULE, PARSE_OP

_BINDINGS = {
    "parse_http": PARSE_OP,
    "encode_component": ENCODE_OP,
    "decode_component": DECODE_OP,
}
REPLY_OPS = "".join(f"op === {json.dumps(op)} || " for op in _BINDINGS.values())
REPLY_TYPES = (
    "      if (" + REPLY_OPS.removesuffix(" || ") + ") return __decodeJson(value);\n"
)
RUNTIME = (
    "__stdlib.set("
    + json.dumps(MODULE)
    + ", () => new Map("
    + json.dumps(list(_BINDINGS.items()))
    + ".map(([name, op]) => [name, __stdlibFunction(value => __broker(op, {value}), 1)])));\n"
)
