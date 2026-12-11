"""Operator controls for stopping at reference-host source statements."""

import json
import os
from io import StringIO
from pathlib import Path
from typing import TextIO

_COMMAND_LIMIT = 4096
_SCRIPT_LIMIT = 65_536
_BREAKPOINT_LIMIT = 1024
_HELP = "Commands: break [source:]line, clear [source:]line, breaks, where, step, continue, quit, help."


def open_console() -> TextIO:
    """Open the controlling console separately from the program's input."""
    try:
        return open("CONIN$" if os.name == "nt" else "/dev/tty", encoding="utf-8")
    except OSError as error:
        raise ValueError(
            "The debugger requires a controlling console or --debug-commands FILE"
        ) from error


def read_commands(path: Path) -> StringIO:
    """Load a bounded command script before the guest can access the file."""
    with path.open("rb") as stream:
        data = stream.read(_SCRIPT_LIMIT + 1)
    if len(data) > _SCRIPT_LIMIT:
        raise ValueError("Debugger command file exceeds 65536 bytes")
    try:
        return StringIO(data.decode("utf-8"), newline=None)
    except UnicodeDecodeError as error:
        raise ValueError("Debugger commands must be valid UTF-8") from error


class SourceDebugger:
    """Pause only at guest statement boundaries and read host-supplied controls."""

    def __init__(
        self, commands: TextIO, output: TextIO, *, interactive: bool = False
    ) -> None:
        self._commands = commands
        self._output = output
        self._interactive = interactive
        self._breakpoints: set[tuple[str, int]] = set()
        self._step = True

    def before_statement(self, source: str, line: int, column: int) -> bool:
        """Return whether the operator permits this paused run to continue."""
        if line < 1 or column < 1:
            return True
        if not self._step and (source, line) not in self._breakpoints:
            return True
        site = f"{json.dumps(source)}:{line}:{column}"
        try:
            self._say(f"Paused at {site}")
            while True:
                if self._interactive:
                    self._say("(thirsty) ", end="")
                raw = self._commands.readline(_COMMAND_LIMIT + 1)
                if not raw:
                    self._say("Debugger command stream ended")
                    return False
                if len(raw) > _COMMAND_LIMIT:
                    self._say("Debugger command exceeds 4096 characters")
                    return False
                line_text = raw.strip()
                if not line_text or line_text.startswith("#"):
                    continue
                words = line_text.split(maxsplit=1)
                result = self._command(
                    words[0], words[1] if len(words) == 2 else "", source, site
                )
                if result is not None:
                    return result
        except (OSError, ValueError, KeyboardInterrupt):
            # A broken operator stream must never resume a paused guest.
            return False

    def breakpoint_selection(self) -> frozenset[tuple[str, int]] | None:
        """Return the selected locations, or None to stop at every statement."""
        return None if self._step else frozenset(self._breakpoints)

    def _say(self, message: str, *, end: str = "\n") -> None:
        print(message, file=self._output, end=end, flush=True)

    def _breakpoint(self, argument: str, current_source: str) -> tuple[str, int] | None:
        source, separator, line_text = argument.rpartition(":")
        if not separator:
            source, line_text = current_source, argument
        source = source.strip().replace("\\", "/")
        if (
            not source
            or not line_text.isascii()
            or not line_text.isdecimal()
            or len(line_text) > 9
            or int(line_text) < 1
        ):
            self._say("Expected a one-based line or source:line")
            return None
        return source, int(line_text)

    def _command(
        self, action: str, argument: str, source: str, site: str
    ) -> bool | None:
        if action in {"break", "clear"}:
            target = self._breakpoint(argument, source)
            if target is not None:
                label = f"{json.dumps(target[0])}:{target[1]}"
                if action == "clear":
                    if target in self._breakpoints:
                        self._breakpoints.remove(target)
                        self._say(f"Cleared breakpoint at {label}")
                    else:
                        self._say(f"No breakpoint at {label}")
                elif (
                    target not in self._breakpoints
                    and len(self._breakpoints) >= _BREAKPOINT_LIMIT
                ):
                    self._say("Debugger breakpoint limit reached")
                else:
                    self._breakpoints.add(target)
                    self._say(f"Breakpoint at {label}")
        elif argument:
            self._say("Unexpected debugger command argument. Type help for commands.")
        elif action in {"step", "continue"}:
            self._step = action == "step"
            return True
        elif action == "quit":
            return False
        elif action == "where":
            self._say(f"At {site}")
        elif action == "breaks":
            if not self._breakpoints:
                self._say("No breakpoints")
            for name, line in sorted(self._breakpoints):
                self._say(f"{json.dumps(name)}:{line}")
        elif action == "help":
            self._say(_HELP)
        else:
            self._say("Unknown debugger command. Type help for commands.")
        return None
