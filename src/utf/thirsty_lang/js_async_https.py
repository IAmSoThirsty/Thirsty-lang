"""Node bindings for portable asynchronous HTTPS requests."""

from utf.thirsty_lang.async_https import (
    BEGIN_GET_OP,
    BEGIN_POST_OP,
    CANCEL_OP,
    JOIN_OP,
    MODULE,
    OPS,
    TASK_TAG,
)
from utf.thirsty_lang.js_https import https_runtime, response_types
from utf.thirsty_lang.js_tasks import ticket_types

REPLY_OPS = "".join(f"op === '{op}' || " for op in OPS)
REPLY_TYPES = ticket_types(
    f"op === '{BEGIN_GET_OP}' || op === '{BEGIN_POST_OP}'", CANCEL_OP
) + response_types(f"op === '{JOIN_OP}'")
RUNTIME = f"""
function __startHttpsTask(op, args) {{
  return __makeTask(__broker(op, args), '{TASK_TAG}', '{JOIN_OP}', '{CANCEL_OP}');
}}
""" + https_runtime(
    MODULE,
    "begin_get",
    "begin_post",
    BEGIN_GET_OP,
    BEGIN_POST_OP,
    "__startHttpsTask",
    f"""  ['join', __stdlibFunction(value => __call(__requireTask(value, '{TASK_TAG}').join, [], 'HTTPS task join'), 1)],
  ['cancel', __stdlibFunction(value => __broker('{CANCEL_OP}', {{value: __requireTask(value, '{TASK_TAG}').ticket}}), 1)],
""",
)
