from __future__ import annotations

from dataclasses import dataclass
from typing import Union


@dataclass(frozen=True, slots=True)
class TermNode:
    value: str
    quoted: bool = False


@dataclass(frozen=True, slots=True)
class NotNode:
    operand: BooleanNode


@dataclass(frozen=True, slots=True)
class AndNode:
    left: BooleanNode
    right: BooleanNode


@dataclass(frozen=True, slots=True)
class OrNode:
    left: BooleanNode
    right: BooleanNode


BooleanNode = Union[TermNode, NotNode, AndNode, OrNode]


@dataclass(frozen=True, slots=True)
class _Token:
    kind: str  # LPAREN, RPAREN, AND, OR, NOT, QUOTED, WORD
    value: str
    pos: int


class BooleanSyntaxError(ValueError):
    pass


def _tokenize(query: str) -> list[_Token]:
    tokens: list[_Token] = []
    i = 0
    n = len(query)
    while i < n:
        ch = query[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "(":
            tokens.append(_Token("LPAREN", "(", i))
            i += 1
            continue
        if ch == ")":
            tokens.append(_Token("RPAREN", ")", i))
            i += 1
            continue
        if ch == '"':
            start = i
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                c = query[i]
                if c == "\\" and i + 1 < n and query[i + 1] == '"':
                    buf.append('"')
                    i += 2
                    continue
                if c == '"':
                    closed = True
                    i += 1
                    break
                buf.append(c)
                i += 1
            if not closed:
                raise BooleanSyntaxError(f"Dấu ngoặc kép chưa đóng tại vị trí {start}.")
            phrase = "".join(buf).strip()
            if not phrase:
                raise BooleanSyntaxError(f"Cụm từ trong ngoặc kép rỗng tại vị trí {start}.")
            tokens.append(_Token("QUOTED", phrase, start))
            continue

        start = i
        while i < n and not query[i].isspace() and query[i] not in ('(', ')', '"'):
            i += 1
        word = query[start:i]
        if word in ("AND", "&&"):
            tokens.append(_Token("AND", "AND", start))
        elif word in ("OR", "||"):
            tokens.append(_Token("OR", "OR", start))
        elif word == "NOT":
            tokens.append(_Token("NOT", "NOT", start))
        else:
            tokens.append(_Token("WORD", word, start))
    return tokens


class _Parser:
    def __init__(self, tokens: list[_Token]) -> None:
        self.tokens = tokens
        self.pos = 0

    def peek(self) -> _Token | None:
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return None

    def consume(self) -> _Token:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def parse(self) -> BooleanNode:
        if not self.tokens:
            raise BooleanSyntaxError("Truy vấn Boolean không được để trống.")
        node = self._parse_or()
        if self.peek() is not None:
            tok = self.peek()
            assert tok is not None
            raise BooleanSyntaxError(
                f"Token không hợp lệ '{tok.value}' tại vị trí {tok.pos}."
            )
        return node

    def _parse_or(self) -> BooleanNode:
        node = self._parse_and()
        while (tok := self.peek()) is not None and tok.kind == "OR":
            self.consume()
            if self.peek() is None or self.peek() == _Token("RPAREN", ")", 0):
                raise BooleanSyntaxError(f"Thiếu toán hạng sau toán tử OR tại vị trí {tok.pos}.")
            right = self._parse_and()
            node = OrNode(node, right)
        return node

    def _parse_and(self) -> BooleanNode:
        node = self._parse_not()
        while (tok := self.peek()) is not None and tok.kind == "AND":
            self.consume()
            if self.peek() is None:
                raise BooleanSyntaxError(f"Thiếu toán hạng sau toán tử AND tại vị trí {tok.pos}.")
            right = self._parse_not()
            node = AndNode(node, right)
        return node

    def _parse_not(self) -> BooleanNode:
        tok = self.peek()
        if tok is not None and tok.kind == "NOT":
            self.consume()
            if self.peek() is None:
                raise BooleanSyntaxError(f"Thiếu toán hạng sau toán tử NOT tại vị trí {tok.pos}.")
            return NotNode(self._parse_not())
        return self._parse_primary()

    def _parse_primary(self) -> BooleanNode:
        tok = self.peek()
        if tok is None:
            raise BooleanSyntaxError("Truy vấn kết thúc đột ngột.")
        if tok.kind == "LPAREN":
            self.consume()
            nxt = self.peek()
            if nxt is not None and nxt.kind == "RPAREN":
                raise BooleanSyntaxError(f"Cặp ngoặc đơn rỗng tại vị trí {tok.pos}.")
            inner = self._parse_or()
            close_tok = self.peek()
            if close_tok is None or close_tok.kind != "RPAREN":
                raise BooleanSyntaxError(f"Thiếu dấu đóng ngoặc ')' cho '(' tại vị trí {tok.pos}.")
            self.consume()
            return inner
        if tok.kind == "QUOTED":
            self.consume()
            return TermNode(tok.value, quoted=True)
        if tok.kind == "WORD":
            words: list[str] = [self.consume().value]
            while (nxt := self.peek()) is not None and nxt.kind == "WORD":
                words.append(self.consume().value)
            joined = " ".join(words)
            return TermNode(joined, quoted=" " in joined)
        raise BooleanSyntaxError(
            f"Toán tử '{tok.value}' đặt sai vị trí tại ký tự {tok.pos}."
        )


def parse_boolean_query(query: str) -> BooleanNode:
    tokens = _tokenize(query.strip())
    return _Parser(tokens).parse()


def validate_boolean_query(query: str) -> list[str]:
    try:
        parse_boolean_query(query)
        return []
    except BooleanSyntaxError as exc:
        return [str(exc)]


def to_openalex(node: BooleanNode) -> str:
    if isinstance(node, TermNode):
        if node.quoted or " " in node.value:
            escaped = node.value.replace('"', '\\"')
            return f'"{escaped}"'
        return node.value
    if isinstance(node, NotNode):
        inner = to_openalex(node.operand)
        if isinstance(node.operand, (AndNode, OrNode)):
            return f"NOT ({inner})"
        return f"NOT {inner}"
    if isinstance(node, AndNode):
        left = _wrap_if_or_oa(node.left)
        right = _wrap_if_or_oa(node.right)
        return f"{left} AND {right}"
    if isinstance(node, OrNode):
        return f"{to_openalex(node.left)} OR {to_openalex(node.right)}"
    raise TypeError(f"Unsupported AST node: {type(node)}")


def _wrap_if_or_oa(node: BooleanNode) -> str:
    rendered = to_openalex(node)
    if isinstance(node, OrNode):
        return f"({rendered})"
    return rendered


def to_s2(node: BooleanNode) -> str:
    if isinstance(node, TermNode):
        if node.quoted or " " in node.value:
            escaped = node.value.replace('"', '\\"')
            return f'"{escaped}"'
        return node.value
    if isinstance(node, NotNode):
        inner = to_s2(node.operand)
        if isinstance(node.operand, (AndNode, OrNode)):
            return f"-({inner})"
        return f"-{inner}"
    if isinstance(node, AndNode):
        left = _wrap_if_or_s2(node.left)
        right = _wrap_if_or_s2(node.right)
        return f"{left} + {right}"
    if isinstance(node, OrNode):
        return f"{to_s2(node.left)} | {to_s2(node.right)}"
    raise TypeError(f"Unsupported AST node: {type(node)}")


def _wrap_if_or_s2(node: BooleanNode) -> str:
    rendered = to_s2(node)
    if isinstance(node, OrNode):
        return f"({rendered})"
    return rendered
