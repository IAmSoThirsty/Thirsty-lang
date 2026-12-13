"""
Thirsty-Lang Lexer
Character-by-character tokenizer with source span tracking and error handling.
"""

from dataclasses import dataclass, field
from string import hexdigits
from typing import TypeGuard

from utf.thirsty_lang.diagnostics import Diagnostic, make_error
from utf.thirsty_lang.source_limits import (
    MAX_SOURCE_TOKENS,
    BoundedDiagnostics,
    SourceLimitError,
    check_source_text,
)
from utf.thirsty_lang.token import KEYWORDS, Token, TokenType

_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"', "'": "'", "0": "\0"}
_SCALAR_ESCAPES = {**_ESCAPES, "r": "\r"}


def _identifier_start(character: str) -> bool:
    return character == "_" or character.isalpha()


def _identifier_continue(character: str) -> bool:
    return character == "_" or character.isalnum()


def is_identifier_spelling(value: object) -> TypeGuard[str]:
    """Recognize one source identifier spelling, including Unicode letters."""
    return (
        type(value) is str
        and bool(value)
        and _identifier_start(value[0])
        and all(_identifier_continue(character) for character in value[1:])
    )


@dataclass(frozen=True)
class SourceComment:
    """Offsets of a comment and the index of the following token."""

    start: int
    end: int
    next_token: int


@dataclass
class SourceLayout:
    """Source offsets for formatting, with EOF at the end of the text."""

    token_offsets: list[tuple[int, int]] = field(default_factory=list)
    comments: list[SourceComment] = field(default_factory=list)


class Lexer:
    """Tokenizes Thirsty-Lang source code into a list of Tokens."""

    def __init__(self, source: str, *, layout: SourceLayout | None = None):
        self.source = source
        self.layout = layout
        self.tokens: list[Token] = []
        self.errors: list[Diagnostic] = BoundedDiagnostics()
        self.start = 0  # start of current lexeme
        self.current = 0  # current position
        self.line = 1
        self.col = 1
        self.line_start = 0  # column offset of line start for span tracking

    def lex(self) -> list[Token]:
        """Tokenize the entire source and return tokens."""
        try:
            check_source_text(self.source)
            while not self._is_at_end():
                self.start = self.current
                self._scan_token()
        except SourceLimitError as error:
            self.tokens.clear()
            span = (self.line, self.col, self.line, self.col)
            self.errors = [make_error("E902", span=span, detail=str(error))]
        except UnicodeEncodeError:
            self.tokens.clear()
            self.errors = [
                Diagnostic("E001", "Source must be valid UTF-8 text", (1, 1, 1, 1))
            ]
        self.tokens.append(
            Token(
                TokenType.EOF,
                "",
                self.line,
                self.col,
                lexical_errors=tuple(self.errors),
            )
        )
        return self.tokens

    def _is_at_end(self) -> bool:
        return self.current >= len(self.source)

    def _advance(self) -> str:
        ch = self.source[self.current]
        self.current += 1
        self.col += 1
        return ch

    def _peek(self) -> str:
        if self._is_at_end():
            return "\0"
        return self.source[self.current]

    def _peek_next(self) -> str:
        if self.current + 1 >= len(self.source):
            return "\0"
        return self.source[self.current + 1]

    def _match(self, expected: str) -> bool:
        if self._is_at_end() or self.source[self.current] != expected:
            return False
        self.current += 1
        self.col += 1
        return True

    def _add_token(
        self,
        token_type: TokenType,
        lexeme: str | None = None,
        *,
        string_start: tuple[int, int] | None = None,
    ) -> None:
        if len(self.tokens) == MAX_SOURCE_TOKENS:
            raise SourceLimitError(f"source exceeds {MAX_SOURCE_TOKENS} tokens")
        text = lexeme if lexeme is not None else self.source[self.start : self.current]
        if self.layout is not None:
            self.layout.token_offsets.append((self.start, self.current))
        line, column = string_start or (self.line, self.start - self.line_start + 1)
        # A string's decoded length cannot tell us where the closing quote was.
        end = (self.line, self.current - self.line_start + 1) if string_start else None
        self.tokens.append(Token(token_type, text, line, column, source_end=end))

    def _error(self, code: str, message: str):
        col = self.start - self.line_start + 1
        self.errors.append(
            Diagnostic(
                code=code,
                message=message,
                span=(self.line, col, self.line, col),
                severity="error",
            )
        )

    def _scan_token(self):
        ch = self._advance()
        handlers = {
            "(": lambda: self._add_token(TokenType.LPAREN),
            ")": lambda: self._add_token(TokenType.RPAREN),
            ":": lambda: self._handle_colon(),
            "{": lambda: self._add_token(TokenType.LBRACE),
            "}": lambda: self._add_token(TokenType.RBRACE),
            "[": lambda: self._add_token(TokenType.LBRACKET),
            "]": lambda: self._add_token(TokenType.RBRACKET),
            ",": lambda: self._add_token(TokenType.COMMA),
            ".": lambda: self._add_token(TokenType.DOT),
            ";": lambda: self._add_token(TokenType.SEMICOLON),
            "+": lambda: self._add_token(TokenType.PLUS),
            "-": lambda: self._handle_minus(),
            "*": lambda: self._add_token(TokenType.STAR),
            "%": lambda: self._add_token(TokenType.PERCENT),
            "|": lambda: self._handle_pipe(),
            "^": lambda: self._add_token(TokenType.HATHAT),
            "\\": lambda: self._add_token(TokenType.BACKSLASH),
            "=": lambda: self._handle_equals(),
            "!": lambda: self._handle_bang(),
            "<": lambda: self._handle_less(),
            ">": lambda: self._handle_greater(),
            "/": lambda: self._handle_slash(),
            '"': lambda: self._string('"'),
            "'": lambda: self._string("'"),
            "\n": lambda: self._handle_newline(),
            " ": lambda: None,
            "\r": lambda: None,
            "\t": lambda: None,
        }
        handler = handlers.get(ch)
        if handler:
            handler()
        elif ch == "@" and self._peek() in ('"', "'"):
            self._string(self._advance(), scalar_escapes=True)
        elif ch.isdigit() or (ch == "0" and self._peek() in "xXbBoO"):
            self._number(ch)
        elif _identifier_start(ch):
            self._identifier()
        else:
            self._error("E001", f"Unrecognized character: '{ch}'")

    def _handle_newline(self):
        self.line += 1
        self.line_start = self.current

    def _handle_minus(self):
        if self._match(">"):
            self._add_token(TokenType.ARROW, "->")
        else:
            self._add_token(TokenType.MINUS)

    def _handle_colon(self):
        if self._match("="):
            self._add_token(TokenType.COLONEQ, ":=")
        else:
            self._add_token(TokenType.COLON)

    def _handle_pipe(self):
        if self._match("|"):
            self._add_token(TokenType.PIPEPIPE, "||")
        elif self._match(">"):
            # The pipe operator is documented as `|>`; accept it as a single
            # token (bare `|` is also accepted as the same operator).
            self._add_token(TokenType.PIPE, "|>")
        else:
            self._add_token(TokenType.PIPE)

    def _handle_equals(self):
        if self._match("="):
            self._add_token(TokenType.EQEQ, "==")
        else:
            self._add_token(TokenType.ASSIGN)

    def _handle_bang(self):
        if self._match("="):
            self._add_token(TokenType.NE, "!=")
        else:
            self._error("E001", "Unrecognized character: '!' (use 'not' for negation)")

    def _handle_less(self):
        if self._match("="):
            self._add_token(TokenType.LE, "<=")
        else:
            self._add_token(TokenType.LT)

    def _handle_greater(self):
        if self._match("="):
            self._add_token(TokenType.GE, ">=")
        else:
            self._add_token(TokenType.GT)

    def _handle_slash(self):
        if self._match("/"):
            # Line comment: consume until end of line
            while self._peek() != "\n" and not self._is_at_end():
                self._advance()
        elif self._match("*"):
            # Block comment: consume until */
            depth = 1
            while depth > 0 and not self._is_at_end():
                if self._peek() == "/" and self._peek_next() == "*":
                    self._advance()
                    self._advance()
                    depth += 1
                elif self._peek() == "*" and self._peek_next() == "/":
                    self._advance()
                    self._advance()
                    depth -= 1
                elif self._peek() == "\n":
                    self._advance()
                    self.line += 1
                    self.line_start = self.current
                else:
                    self._advance()
            if depth > 0:
                self._error("E003", "Unterminated block comment")
        else:
            self._add_token(TokenType.SLASH)
            return
        if self.layout is not None:
            self.layout.comments.append(
                SourceComment(self.start, self.current, len(self.tokens))
            )

    def _identifier(self):
        while _identifier_continue(self._peek()):
            self._advance()
        text = self.source[self.start : self.current]
        token_type = KEYWORDS.get(text, TokenType.IDENTIFIER)
        self._add_token(token_type, text)

    def _number(self, first: str):
        # Detect prefix-based numbers
        if first == "0" and not self._is_at_end():
            nxt = self.source[self.current]
            if nxt in "xX":
                self._advance()
                return self._hex_number()
            elif nxt in "bB":
                self._advance()
                return self._binary_number()
            elif nxt in "oO":
                self._advance()
                return self._octal_number()

        # Regular int or float
        while self._peek().isdigit():
            self._advance()

        is_float = False
        if self._peek() == "." and self._peek_next().isdigit():
            is_float = True
            self._advance()
            while self._peek().isdigit():
                self._advance()

        if self._peek() in "eE":
            is_float = True
            self._advance()
            if self._peek() in "+-":
                self._advance()
            while self._peek().isdigit():
                self._advance()

        text = self.source[self.start : self.current]
        if is_float:
            self._add_token(TokenType.FLOAT, text)
        else:
            self._add_token(TokenType.INT, text)

    def _hex_number(self):
        while self._peek().isalnum():
            self._advance()
        text = self.source[self.start : self.current]
        self._add_token(TokenType.INT, text)

    def _binary_number(self):
        while self._peek() in "01":
            self._advance()
        text = self.source[self.start : self.current]
        self._add_token(TokenType.INT, text)

    def _octal_number(self):
        while self._peek() in "01234567":
            self._advance()
        text = self.source[self.start : self.current]
        self._add_token(TokenType.INT, text)

    def _scalar_escape(self) -> str | None:
        """Read at most six ASCII hexadecimal digits after a backslash-u."""
        if not self._match("{"):
            return None
        start = self.current
        while self.current - start < 6 and self._peek() in hexdigits:
            self._advance()
        if self.current == start or not self._match("}"):
            return None
        value = int(self.source[start : self.current - 1], 16)
        if value > 0x10FFFF or 0xD800 <= value <= 0xDFFF:
            return None
        return chr(value)

    def _string(self, quote: str, *, scalar_escapes: bool = False) -> None:
        start = (self.line, self.start - self.line_start + 1)
        text_parts: list[str] = []
        while not self._is_at_end() and self._peek() != quote:
            column = self.current - self.line_start + 1
            ch = self._advance()
            if ch != "\\":
                if ch == "\n":
                    self._handle_newline()
                text_parts.append(ch)
                continue
            if self._is_at_end():
                break
            esc = self._advance()
            if not scalar_escapes:
                text_parts.append(_ESCAPES.get(esc, esc))
            else:
                decoded = (
                    self._scalar_escape() if esc == "u" else _SCALAR_ESCAPES.get(esc)
                )
                if decoded is None:
                    self.errors.append(
                        make_error(
                            "E004",
                            span=(
                                self.line,
                                column,
                                self.line,
                                self.current - self.line_start + 1,
                            ),
                        )
                    )
                else:
                    text_parts.append(decoded)
            if esc == "\n":
                self._handle_newline()

        if not self._match(quote):
            self.errors.append(make_error("E002", span=(*start, *start)))
        self._add_token(TokenType.STRING, "".join(text_parts), string_start=start)

    def get_errors(self) -> list[Diagnostic]:
        return self.errors
