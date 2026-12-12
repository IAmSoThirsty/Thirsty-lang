"""Private host-side task handles and strict broker replies for generated Node."""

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
function __makeTask(ticket, tag, joinOp) {
  const handle = Object.freeze(Object.create(null));
  const join = __captureMode(() => {
    if (__pure) throw new Error('Network tasks are not allowed in a pure module');
    return __broker(joinOp, {value: ticket});
  });
  __taskHandles.set(handle, {ticket, tag, join});
  __nominalValues.set(handle, {name: 'Task', tag});
  return handle;
}
function __requireTask(value, tag) {
  const task = __taskHandles.get(value);
  if (!task || task.tag !== tag) throw new TypeError('Expected a task of the matching kind');
  return task;
}
"""
