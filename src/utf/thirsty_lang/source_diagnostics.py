"""Source locations for ordinary reference and governed Node runtime errors."""

from __future__ import annotations

import json
import re
from pathlib import Path

_LOCATION = "_thirsty_runtime_location"
_START = "\x00"
_END = "\x00e\x00"
_MARKER = re.compile("\x00(?:([sd])([0-9]+):([0-9]+)|m([0-9]+)|e)\x00")
_JS_STEP = re.compile(r" *(__step\()")

# Generated coordinates are zero-based UTF-16, as required by Node Inspector.
DebugSite = tuple[int, int, str, int, int]
JS_LOCATION_REPORT = "  __reportGuestLocation(error);"
_DIAGNOSTIC_CALL = "\n" + JS_LOCATION_REPORT
_DIAGNOSTIC_START = "\n// Thirsty-Lang runtime source map\n"


def guest_source_name(sources: tuple[Path, ...]) -> str:
    """Name a guest source relative to the entry module without exposing its root."""
    if not sources:
        return "<source>"
    current = sources[-1]
    root = sources[0].parent
    return (
        current.relative_to(root).as_posix()
        if current.is_relative_to(root)
        else current.name
    )


def record_location(
    error: Exception,
    token: object,
    sources: tuple[Path, ...],
    span: tuple[int, int, int, int],
    *,
    debug: bool = False,
) -> None:
    if span[0] < 1 or span[1] < 1:
        return
    attributes = BaseException.__getattribute__(error, "__dict__")
    previous = attributes.get(_LOCATION)
    previous = previous if type(previous) is tuple and len(previous) == 2 else None
    if previous is not None and previous[0] is token:
        return
    note = f"at {json.dumps(guest_source_name(sources))}:{span[0]}:{span[1]}"
    attributes[_LOCATION] = (token, note)
    if debug:
        notes = attributes.setdefault("__notes__", [])
        if type(notes) is list:
            if previous is not None and previous[1] in notes:
                notes.remove(previous[1])
            notes.append(note)


def runtime_location(error: Exception) -> str | None:
    stored = BaseException.__getattribute__(error, "__dict__").get(_LOCATION)
    return stored[1] if type(stored) is tuple and len(stored) == 2 else None


def mark_js_expression(code: str, span: tuple[int, int, int, int]) -> str:
    if span[0] < 1 or span[1] < 1:
        return code
    return f"{_START}s{span[0]}:{span[1]}{_START}{code}{_END}"


def mark_js_lines(
    lines: list[str],
    start: int,
    *,
    span: tuple[int, int, int, int] | None = None,
    module: int | None = None,
    statement: bool = False,
) -> None:
    if start == len(lines):
        return
    if span is not None and span[0] > 0 and span[1] > 0:
        kind = "d" if statement and _JS_STEP.match(lines[start]) else "s"
        opening = f"{_START}{kind}{span[0]}:{span[1]}{_START}"
    elif module is not None:
        opening = f"{_START}m{module}{_START}"
    else:
        return
    lines[start] = opening + lines[start]
    lines[-1] += _END


def emit_js_locations(
    marked: str, sources: tuple[str, ...], *, debug_sites: list[DebugSite] | None = None
) -> str:
    """Strip compiler markers and describe the exact generated columns they enclose."""
    output: list[str] = []
    ranges: dict[int, list[list[int]]] = {}
    stack: list[int | tuple[int, int]] = []
    module: int | None = None
    location: tuple[int, int] | None = None
    line, column, offset = 1, 1, 0

    def append(fragment: str) -> None:
        nonlocal line, column
        output.append(fragment)
        parts = fragment.split("\n")
        for index, part in enumerate(parts):
            if index:
                line, column = line + 1, 1
            if part:
                next_column = column + len(part.encode("utf-16-le")) // 2
                if module is not None and location is not None:
                    entries = ranges.setdefault(line, [])
                    position = [module, *location]
                    if (
                        entries
                        and entries[-1][1] == column
                        and entries[-1][2:] == position
                    ):
                        entries[-1][1] = next_column
                    else:
                        entries.append([column, next_column, *position])
                column = next_column

    for marker in _MARKER.finditer(marked):
        append(marked[offset : marker.start()])
        kind, recorded_line, recorded_column, recorded_module = marker.groups()
        if recorded_line is not None:
            assert module is not None and recorded_column is not None
            location = (int(recorded_line), int(recorded_column))
            stack.append(location)
            if kind == "d" and debug_sites is not None:
                step = _JS_STEP.match(marked, marker.end())
                assert step is not None
                debug_sites.append(
                    (
                        line - 1,
                        column - 1 + step.start(1) - marker.end(),
                        sources[module],
                        *location,
                    )
                )
        elif recorded_module is not None:
            assert not stack
            module = int(recorded_module)
            stack.append(module)
        elif isinstance(stack.pop(), int):
            module = None
        location = stack[-1] if stack and isinstance(stack[-1], tuple) else None
        offset = marker.end()
    append(marked[offset:])
    assert not stack
    code = "".join(output)
    assert _START not in code and _DIAGNOSTIC_CALL in code
    data = json.dumps(ranges, separators=(",", ":"))
    labels = json.dumps([json.dumps(path) for path in sources], separators=(",", ":"))
    return (
        code
        + _DIAGNOSTIC_START
        + _NODE_REPORT.replace("/*RANGES*/", data).replace("/*LABELS*/", labels)
    )


def previous_location_projection(expected: str) -> str:
    """Recover the previous bytes from trusted current compiler output."""
    code, marker, runtime = expected.rpartition(_DIAGNOSTIC_START)
    if not marker:
        return expected
    if not runtime.startswith("function __reportGuestLocation("):
        return expected
    if code.count(_DIAGNOSTIC_CALL) != 1:
        return expected
    return code.replace(_DIAGNOSTIC_CALL, "", 1)


_NODE_REPORT = r"""function __reportGuestLocation(error) {
  if (!(error instanceof Error) || __isTerminal(error)) return;
  const previous = Error.prepareStackTrace;
  try {
    Error.prepareStackTrace = (_error, frames) => frames;
    const frames = error.stack;
    if (!Array.isArray(frames)) return;
    const ranges = /*RANGES*/;
    const labels = /*LABELS*/;
    for (const frame of frames) {
      const filename = frame.getFileName();
      if (filename !== '[stdin]' && filename !== 'verified-thirsty-program.js') continue;
      const column = frame.getColumnNumber();
      for (const [start, end, module, line, col] of ranges[frame.getLineNumber()] ?? []) {
        if (start <= column && column < end) {
          const label = module === 0 ? (process.env.THIRSTY_JS_ENTRY_NAME ?? labels[0]) : labels[module];
          console.error('  at ' + label + ':' + line + ':' + col);
          return;
        }
      }
    }
  } catch {
    // A diagnostic must never change the original exit status.
  } finally {
    Error.prepareStackTrace = previous;
  }
}
"""
