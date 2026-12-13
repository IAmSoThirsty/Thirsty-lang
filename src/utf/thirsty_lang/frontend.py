"""Shared source parsing for compiler commands and development tools."""

from utf.thirsty_lang.ast import Program
from utf.thirsty_lang.diagnostics import Diagnostic
from utf.thirsty_lang.lexer import Lexer, SourceLayout
from utf.thirsty_lang.parser import Parser
from utf.thirsty_lang.source_limits import check_source_text, normalize_source
from utf.thirsty_lang.token import Token


def parse_source(
    source: str, *, layout: SourceLayout | None = None
) -> tuple[Program, list[Diagnostic], str, list[Token]]:
    """Apply compiler bounds and return the AST, diagnostics, text and tokens."""
    check_source_text(source)
    source = normalize_source(source)
    lexer = Lexer(source, layout=layout)
    tokens = lexer.lex()
    parser = Parser(tokens)
    program = parser.parse()
    # The parser imports lexical diagnostics from the EOF token.
    return program, parser.errors.copy(), source, tokens
