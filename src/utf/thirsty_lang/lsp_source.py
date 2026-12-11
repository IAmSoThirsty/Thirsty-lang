"""Compiler diagnostics and declaration outlines for an in-memory document."""

from bisect import bisect_left
from dataclasses import fields, is_dataclass

from utf.thirsty_lang.ast import (
    ClassDecl,
    EnumDecl,
    FunctionDecl,
    GeneratorDecl,
    GovernedFunctionDecl,
    InterfaceDecl,
    IterableFountainDecl,
    MorphDef,
    Program,
    StructDecl,
    TypeAliasDecl,
    VariableDecl,
)
from utf.thirsty_lang.checker import check_ast
from utf.thirsty_lang.diagnostics import make_error
from utf.thirsty_lang.frontend import parse_source
from utf.thirsty_lang.source_limits import MAX_FRONTEND_DIAGNOSTICS, SourceLimitError
from utf.thirsty_lang.token import Token, TokenType

_SYMBOL_LIMIT = 2048
_SYMBOL_KINDS = {
    ClassDecl: 5,
    IterableFountainDecl: 5,
    EnumDecl: 10,
    FunctionDecl: 12,
    GeneratorDecl: 12,
    GovernedFunctionDecl: 12,
    InterfaceDecl: 11,
    MorphDef: 12,
    StructDecl: 23,
    TypeAliasDecl: 26,
    VariableDecl: 13,
}
_SEVERITIES = {"error": 1, "warning": 2, "info": 3, "hint": 4}


class _Positions:
    def __init__(self, source: str) -> None:
        self.lines = source.split("\n")
        self.non_bmp: dict[int, list[int]] = {}

    def position(self, line: int, column: int) -> dict[str, int]:
        line = min(max(0, line - 1), len(self.lines) - 1)
        offset = min(max(0, column - 1), len(self.lines[line]))
        if line not in self.non_bmp:
            self.non_bmp[line] = [
                index
                for index, char in enumerate(self.lines[line])
                if ord(char) > 0xFFFF
            ]
        return {
            "line": line,
            "character": offset + bisect_left(self.non_bmp[line], offset),
        }

    def range(self, span: tuple) -> dict:
        start = self.position(*span[:2])
        end = self.position(*span[2:])
        if (end["line"], end["character"]) < (start["line"], start["character"]):
            end = start.copy()
        return {"start": start, "end": end}


def _outline(
    program: Program, tokens: list[Token], positions: _Positions
) -> list[dict]:
    identifiers = sorted(
        (token.line, token.col, token.lexeme)
        for token in tokens
        if token.type == TokenType.IDENTIFIER
    )
    remaining = _SYMBOL_LIMIT
    result: list[dict] = []

    def visit(value, symbols: list[dict], in_class: bool = False) -> None:
        nonlocal remaining
        if not remaining:
            return
        if isinstance(value, (list, tuple)):
            for item in value:
                visit(item, symbols, in_class)
            return
        kind = _SYMBOL_KINDS.get(type(value))
        if kind is not None:
            remaining -= 1
            name = value.name
            span = value.span
            start = bisect_left(identifiers, (*span[:2], ""))
            selection = (*span[:2], *span[:2])
            for index in range(start, len(identifiers)):
                line, col, identifier = identifiers[index]
                if (line, col) >= span[2:]:
                    break
                if identifier == name:
                    selection = (line, col, line, col + len(name))
                    break

            children: list[dict] = []
            symbol = {
                "name": name,
                "kind": 6 if in_class and kind == 12 else kind,
                "range": positions.range(span),
                "selectionRange": positions.range(selection),
            }
            if isinstance(value, TypeAliasDecl):
                symbol["detail"] = value.target
            elif isinstance(value, VariableDecl) and value.var_type:
                symbol["detail"] = value.var_type
            symbols.append(symbol)
            visit_members(value, children, isinstance(value, ClassDecl))
            if children:
                symbol["children"] = children
        elif is_dataclass(value):
            visit_members(value, symbols, in_class)

    def visit_members(value, symbols: list[dict], in_class: bool) -> None:
        for field in fields(value):
            if field.name != "span":
                visit(getattr(value, field.name), symbols, in_class)

    visit(program.stmts, result)
    return result


def analyze_document(text: str) -> tuple[list[dict], list[dict]]:
    """Check an editor snapshot as source data and return its diagnostics and outline."""
    try:
        ast, errors, source, tokens = parse_source(text)
    except SourceLimitError as exc:
        errors = [make_error("E901", span=(1, 1, 1, 1), detail=str(exc))]
        source, ast, tokens = "", None, []
    except UnicodeEncodeError:
        errors = [
            make_error("E901", span=(1, 1, 1, 1), detail="invalid Unicode source")
        ]
        source, ast, tokens = "", None, []
    positions = _Positions(source)
    symbols: list[dict] = []
    if ast is not None and not errors:
        errors = check_ast(ast)
        symbols = _outline(ast, tokens, positions)

    return [
        {
            "range": positions.range(error.span),
            "code": error.code,
            "severity": _SEVERITIES[error.severity],
            "source": "thirsty-lang",
            "message": error.message,
        }
        for error in errors[:MAX_FRONTEND_DIAGNOSTICS]
    ], symbols
