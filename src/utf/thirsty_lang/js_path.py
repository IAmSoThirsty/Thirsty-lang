"""Bounded access to the reference pathname operations from governed Node."""

import json

from utf.thirsty_lang.text_tools import MAX_TEXT_BYTES, text_size

PATH_MODULE = "thirst::path"
PATH_LEXICAL = {
    "path-join": ("join", 1, 256),
    "path-dirname": ("dirname", 1, 1),
    "path-basename": ("basename", 1, 1),
    "path-ext": ("ext", 1, 1),
}
PATH_READS = {
    "path-absolute": ("absolute", 1, 1),
    "path-relative": ("relative", 1, 2),
}
PATH_OPERATIONS = PATH_LEXICAL | PATH_READS
PATH_READ_TARGETS = tuple(f"{PATH_MODULE}.{name}" for name, _, _ in PATH_READS.values())


def path_arguments(operation: str, value: object) -> tuple[str, ...]:
    _, minimum, maximum = PATH_OPERATIONS[operation]
    if type(value) is not list or not minimum <= len(value) <= maximum:
        raise ValueError("Invalid pathname argument count")
    size = 0
    for item in value:
        size += text_size(item)
        if size > MAX_TEXT_BYTES:
            raise ValueError("Pathname arguments exceed the combined UTF-8 byte limit")
    return tuple(value)


def path_read_target(operation: str, first: str) -> str:
    name, _, _ = PATH_READS[operation]
    base = f"{PATH_MODULE}.{name}"
    return f"{base}:{first}" if first else base


def path_response(operation: str, args: tuple[str, ...]) -> bytes:
    """After admission, call the same pathname implementation as the reference host."""
    from utf.thirsty_lang.module_system import resolve_import, validate_stdlib_exports

    namespace = resolve_import(PATH_MODULE)
    validate_stdlib_exports(PATH_MODULE, namespace)
    if not isinstance(namespace, dict):
        raise TypeError("Reference path namespace unavailable")
    name, _, _ = PATH_OPERATIONS[operation]
    result = namespace[name](*args)
    text_size(result)
    return json.dumps(result, ensure_ascii=True).encode("ascii")


PATH_RUNTIME = (
    f"const __pathLexical = {json.dumps(PATH_LEXICAL)};\n"
    f"const __pathReads = {json.dumps(PATH_READS)};\n"
    + r"""
function __localPathname(name, values) {
  const windows = process.platform === 'win32';
  const separator = windows ? '\\' : '/';
  const isSeparator = item => item === '/' || (windows && item === '\\');
  // Complex Windows drive and share spellings follow the installed Python's rules.
  if (windows && values.some(text =>
    text.includes(':') || (isSeparator(text[0]) && isSeparator(text[1]))
  )) return undefined;

  const first = values[0];
  if (name === 'join') {
    let result = first;
    for (let i = 1; i < values.length; i++) {
      const component = values[i];
      if (!result || isSeparator(component[0])) result = component;
      else result += (isSeparator(result.at(-1)) ? '' : separator) + component;
    }
    return result;
  }

  const slash = first.lastIndexOf('/');
  const last = windows ? Math.max(slash, first.lastIndexOf('\\')) : slash;
  if (name === 'dirname') {
    let end = last + 1;
    while (end > 0 && isSeparator(first[end - 1])) end--;
    return first.slice(0, end || last + 1);
  }
  const base = first.slice(last + 1);
  if (name === 'basename') return base;
  const dot = base.lastIndexOf('.');
  return dot > 0 && /[^.]/.test(base.slice(0, dot)) ? base.slice(dot) : '';
}
function __pathModule() {
  const bindings = new Map();
  for (const [operations, dispatch] of [[__pathLexical, __broker], [__pathReads, __readInput]]) {
    for (const [op, [name, minimum, maximum]] of Object.entries(operations)) {
      bindings.set(name, __stdlibFunction((...value) => {
        let size = 0;
        for (const item of value) size = __checkTextSize(size + __textSize(item));
        if (operations === __pathLexical) {
          const local = __localPathname(name, value);
          if (local !== undefined) {
            __textSize(local);
            return local;
          }
        }
        return dispatch(op, {value});
      }, minimum, maximum));
    }
  }
  return bindings;
}
"""
)
