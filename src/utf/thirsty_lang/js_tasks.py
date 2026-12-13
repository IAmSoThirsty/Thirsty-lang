"""Private host-side task handles and strict broker replies for generated Node."""

from utf.thirsty_lang.async_dns import TASK_TAG as DNS_TAG
from utf.thirsty_lang.async_https import TASK_TAG as HTTPS_TAG
from utf.thirsty_lang.task_operations import MODULE, READY_OP, WAIT_ALL_OP, WAIT_ANY_OP
from utf.thirsty_lang.task_scope import MAX_PENDING_TASKS, MAX_WAIT_MS


def ticket_types(begin: str, cancel: str) -> str:
    return f"""
      if ({begin}) {{
        if (typeof value !== 'string' || !/^[0-9a-f]{{32}}$/.test(value)) throw new Error('Invalid task ticket');
        return value;
      }}
      if (op === '{cancel}') {{
        if (value !== true) throw new Error('Invalid task cancellation reply');
        return value;
      }}
"""


RUNTIME = """
const __taskHandles = new WeakMap();
function __makeTask(ticket, tag, joinOp, cancelOp) {
  const handle = Object.freeze(Object.create(null));
  const join = __captureMode(() => {
    if (__pure) throw new Error('Network tasks are not allowed in a pure module');
    return __broker(joinOp, {value: ticket});
  });
/*__TASK_READY_CAPTURE__*/  __taskHandles.set(handle, {ticket, tag, join, cancelOp/*__TASK_OBSERVATION_MEMBERS__*/});
  __nominalValues.set(handle, {name: 'Task', tag});
  return handle;
}
function __requireTask(value, tag) {
  const task = __taskHandles.get(value);
  if (!task) throw new TypeError('Expected a Task');
  if (tag !== undefined && task.tag !== tag) throw new TypeError('Expected a task of the matching kind');
  return task;
}
"""


_OBSERVATION_CAPTURE = f"""  const ready = __captureMode(() => {{
    if (__pure) throw new Error('Network tasks are not allowed in a pure module');
    return __broker('{READY_OP}', {{value: ticket, kind: tag}});
  }});
  const waitEntry = __captureMode(() => {{
    if (__pure) throw new Error('Network tasks are not allowed in a pure module');
    const effects = __effectBound === null ? null : Array.from(__effectBound, effect => JSON.parse(effect));
    return {{ticket, kind: tag, effects}};
  }});
"""


def task_runtime(operations: bool) -> str:
    return RUNTIME.replace(
        "/*__TASK_READY_CAPTURE__*/", _OBSERVATION_CAPTURE if operations else ""
    ).replace(
        "/*__TASK_OBSERVATION_MEMBERS__*/",
        ", ready, waitEntry" if operations else "",
    )


REPLY_OPS = (
    f"op === '{READY_OP}' || op === '{WAIT_ANY_OP}' || op === '{WAIT_ALL_OP}' || "
)
REPLY_TYPES = f"""      if (op === '{READY_OP}' || op === '{WAIT_ALL_OP}') {{
        if (typeof value !== 'boolean') throw new Error('Invalid task readiness reply');
        return value;
      }}
      if (op === '{WAIT_ANY_OP}') {{
        if (!Number.isInteger(value) || value < -1 || value >= {MAX_PENDING_TASKS}) {{
          throw new Error('Invalid task wait reply');
        }}
        return BigInt(value);
      }}
"""
_JOIN_SIGNATURE = "@stdlib/task-join"
JOIN_ASSIGN = f"""  if (source === '{_JOIN_SIGNATURE}') {{
    if (!Array.isArray(target) || target[0] !== 'Callable' || target.length !== 3) return false;
    const argument = target[2];
    if (!Array.isArray(argument) || argument[0] !== 'Task') return false;
    switch (argument[1]) {{
      case 'Any': return __assignContract('Any', target[1], exact);
      case '{DNS_TAG}': return __assignContract(['Tuple', 'String'], target[1], exact);
      case '{HTTPS_TAG}': return __assignContract(['Dict', 'Any'], target[1], exact);
      default: return false;
    }}
  }}
"""


def operations_runtime(callables: bool) -> str:
    signature = (
        f"__callableSignatures.set(__taskJoin, '{_JOIN_SIGNATURE}');\n"
        if callables
        else ""
    )
    return f"""
const __taskJoin = __stdlibFunction(value => __call(__requireTask(value).join, [], 'Task join'), 1);
{signature}const __taskWait = op => __stdlibFunction((timeout, ...values) => {{
    if (typeof timeout !== 'bigint' || timeout < 0n || timeout > {MAX_WAIT_MS}n) {{
      throw new RangeError('Task wait timeout must be an Int from 0 to {MAX_WAIT_MS} milliseconds');
    }}
    const handles = values.map(value => __requireTask(value));
    if (new Set(handles).size !== handles.length) throw new Error('Task wait requires distinct handles');
    const entries = handles.map(task => __call(task.waitEntry, [], 'Task wait restrictions'));
    const completed = __broker(op, {{value: entries, timeout_ms: Number(timeout)}});
    if (op === '{WAIT_ANY_OP}' && completed >= BigInt(entries.length)) {{
      __failTerminal('Invalid task wait reply');
    }}
    return completed;
}}, 2, {MAX_PENDING_TASKS + 1});
__stdlib.set('{MODULE}', () => new Map([
  ['join', __taskJoin],
  ['ready', __stdlibFunction(value => __call(__requireTask(value).ready, [], 'Task readiness'), 1)],
  ['cancel', __stdlibFunction(value => {{
    const task = __requireTask(value);
    return __broker(task.cancelOp, {{value: task.ticket}});
  }}, 1)],
  ['wait_any', __taskWait('{WAIT_ANY_OP}')],
  ['wait_all', __taskWait('{WAIT_ALL_OP}')],
]));
"""
