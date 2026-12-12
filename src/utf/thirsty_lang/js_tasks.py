"""Private host-side task handles and strict broker replies for generated Node."""

from utf.thirsty_lang.async_dns import TASK_TAG as DNS_TAG
from utf.thirsty_lang.async_https import TASK_TAG as HTTPS_TAG
from utf.thirsty_lang.task_operations import MODULE, READY_OP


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
/*__TASK_READY_CAPTURE__*/  __taskHandles.set(handle, {ticket, tag, join, cancelOp/*__TASK_READY_MEMBER__*/});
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



_READY_CAPTURE = f"""  const ready = __captureMode(() => {{
    if (__pure) throw new Error('Network tasks are not allowed in a pure module');
    return __broker('{READY_OP}', {{value: ticket, kind: tag}});
  }});
"""


def task_runtime(operations: bool) -> str:
    return RUNTIME.replace("/*__TASK_READY_CAPTURE__*/", _READY_CAPTURE if operations else "").replace(
        "/*__TASK_READY_MEMBER__*/", ", ready" if operations else "",
    )


REPLY_OPS = f"op === '{READY_OP}' || "
REPLY_TYPES = f"""      if (op === '{READY_OP}') {{
        if (typeof value !== 'boolean') throw new Error('Invalid task readiness reply');
        return value;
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
    signature = f"__callableSignatures.set(__taskJoin, '{_JOIN_SIGNATURE}');\n" if callables else ""
    return f"""
const __taskJoin = __stdlibFunction(value => __call(__requireTask(value).join, [], 'Task join'), 1);
{signature}__stdlib.set('{MODULE}', () => new Map([
  ['join', __taskJoin],
  ['ready', __stdlibFunction(value => __call(__requireTask(value).ready, [], 'Task readiness'), 1)],
  ['cancel', __stdlibFunction(value => {{
    const task = __requireTask(value);
    return __broker(task.cancelOp, {{value: task.ticket}});
  }}, 1)],
]));
"""
