from __future__ import annotations
from dataclasses import dataclass
import re

KEYWORDS = {
    "function": "FUNCTION", "returns": "RETURNS", "requires": "REQUIRES",
    "ensures": "ENSURES", "uses": "USES", "if": "IF", "else": "ELSE",
    "while": "WHILE", "invariant": "INVARIANT", "assert": "ASSERT",
    "assume": "ASSUME", "return": "RETURN", "int": "TYPE_INT",
    "bool": "TYPE_BOOL", "true": "TRUE", "false": "FALSE",
    "length": "LENGTH", "forall": "FORALL", "exists": "EXISTS",
}

@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    line: int
    column: int

class LexError(Exception):
    def __init__(self, message: str, line: int, column: int):
        super().__init__(f"Лексическая ошибка ({line}:{column}): {message}")
        self.message, self.line, self.column = message, line, column

class Lexer:
    _two_char = {"==": "EQ", "!=": "NE", "<=": "LE", ">=": "GE", "->": "IMPLIES", "=>": "IMPLIES"}
    _single = {
        "(": "LPAREN", ")": "RPAREN", "{": "LBRACE", "}": "RBRACE",
        "[": "LBRACKET", "]": "RBRACKET", ",": "COMMA", ":": "COLON",
        ";": "SEMICOLON", "=": "ASSIGN", ">": "GT", "<": "LT",
        "+": "PLUS", "-": "MINUS", "*": "STAR", "/": "SLASH",
        "|": "PIPE",
    }

    def __init__(self, source: str):
        self.source = source
        self.pos = 0
        self.line = 1
        self.column = 1

    def _advance(self, text: str) -> None:
        for ch in text:
            if ch == "\n":
                self.line += 1
                self.column = 1
            else:
                self.column += 1
        self.pos += len(text)

    def tokenize(self) -> list[Token]:
        out: list[Token] = []
        s = self.source
        while self.pos < len(s):
            ch = s[self.pos]
            if ch.isspace():
                self._advance(ch)
                continue
            if s.startswith("//", self.pos):
                end = s.find("\n", self.pos)
                if end < 0: end = len(s)
                self._advance(s[self.pos:end])
                continue
            line, col = self.line, self.column
            pair = s[self.pos:self.pos + 2]
            if pair in self._two_char:
                out.append(Token(self._two_char[pair], pair, line, col))
                self._advance(pair)
                continue
            if "0" <= ch <= "9":
                m = re.match(r"(?:0|[1-9][0-9]*)", s[self.pos:])
                assert m
                value = m.group(0)
                out.append(Token("INT", value, line, col))
                self._advance(value)
                continue
            if ("A" <= ch <= "Z") or ("a" <= ch <= "z") or ch == "_":
                m = re.match(r"[A-Za-z_][A-Za-z0-9_]*", s[self.pos:])
                assert m
                value = m.group(0)
                out.append(Token(KEYWORDS.get(value, "IDENT"), value, line, col))
                self._advance(value)
                continue
            kind = self._single.get(ch)
            if kind:
                out.append(Token(kind, ch, line, col))
                self._advance(ch)
                continue
            raise LexError(f"неизвестный символ {ch!r}", line, col)
        out.append(Token("EOF", "", self.line, self.column))
        return out

def tokenize(source: str) -> list[Token]:
    return Lexer(source).tokenize()
