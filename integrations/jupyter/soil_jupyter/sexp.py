# SPDX-License-Identifier: MIT OR Apache-2.0
"""Small read-only S-expression helpers for REPL framing.

This is not a Soil evaluator. It only parses the presentation line that the
existing REPL emits, and splits source files into top-level forms so the REPL
can install multi-line definitions one complete form at a time.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator


class SexprError(ValueError):
    pass


class Symbol(str):
    pass


class Keyword(str):
    pass


@dataclass(frozen=True)
class Form:
    value: object
    start: int
    end: int


class _Reader:
    def __init__(self, text: str):
        self.text = text
        self.index = 0

    def skip_space(self) -> None:
        while self.index < len(self.text):
            char = self.text[self.index]
            if char.isspace():
                self.index += 1
                continue
            if char == ";":
                while self.index < len(self.text) and self.text[self.index] != "\n":
                    self.index += 1
                continue
            break

    def parse(self) -> object:
        self.skip_space()
        if self.index >= len(self.text):
            raise SexprError("unexpected end of input")
        char = self.text[self.index]
        if char == "(":
            return self.parse_list()
        if char == "'":
            self.index += 1
            return [Symbol("quote"), self.parse()]
        if char == '"':
            return self.parse_string()
        start = self.index
        while self.index < len(self.text):
            char = self.text[self.index]
            if char.isspace() or char in "();'":
                break
            self.index += 1
        if start == self.index:
            raise SexprError(f"unexpected character {self.text[self.index]!r}")
        return self.atom(self.text[start:self.index])

    def parse_list(self) -> list[object]:
        self.index += 1
        values: list[object] = []
        while True:
            self.skip_space()
            if self.index >= len(self.text):
                raise SexprError("unterminated list")
            if self.text[self.index] == ")":
                self.index += 1
                return values
            values.append(self.parse())

    def parse_string(self) -> str:
        self.index += 1
        out: list[str] = []
        while self.index < len(self.text):
            char = self.text[self.index]
            self.index += 1
            if char == '"':
                return "".join(out)
            if char != "\\":
                out.append(char)
                continue
            if self.index >= len(self.text):
                raise SexprError("unterminated string escape")
            escaped = self.text[self.index]
            self.index += 1
            out.append({"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}.get(escaped, escaped))
        raise SexprError("unterminated string")

    @staticmethod
    def atom(text: str) -> object:
        if text.startswith(":"):
            return Keyword(text[1:])
        if text == "nil":
            return Symbol("nil")
        try:
            return int(text, 10)
        except ValueError:
            pass
        try:
            return float(text)
        except ValueError:
            pass
        return Symbol(text)


def parse_one(text: str) -> object:
    reader = _Reader(text)
    return reader.parse()


def parse_document(text: str) -> list[Form]:
    reader = _Reader(text)
    forms: list[Form] = []
    while True:
        reader.skip_space()
        if reader.index >= len(text):
            return forms
        start = reader.index
        value = reader.parse()
        forms.append(Form(value, start, reader.index))


def split_forms(text: str) -> list[str]:
    """Return top-level source slices, dropping comments/whitespace between them."""
    forms = parse_document(text)
    return [text[form.start:form.end] for form in forms]


def normalize_source(text: str) -> str:
    """Collapse a source block to one REPL input line.

    The native REPL reads one line at a time. Comments and whitespace outside
    strings are removed so a multi-line definition can be sent as one complete
    form. Literal newlines inside a string are rejected rather than silently
    changing the value.
    """
    out: list[str] = []
    index = 0
    in_string = False
    escaped = False
    while index < len(text):
        char = text[index]
        if in_string:
            if char in "\r\n":
                raise SexprError("literal newlines inside strings are not supported by the line REPL")
            out.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            out.append(char)
            index += 1
            continue
        if char == ";":
            while index < len(text) and text[index] != "\n":
                index += 1
            continue
        if char.isspace():
            if out and out[-1] != " ":
                out.append(" ")
            index += 1
            continue
        out.append(char)
        index += 1
    result = "".join(out).strip()
    if not result:
        raise SexprError("empty Soil cell")
    return result


def field(node: object, name: str) -> object | None:
    """Read a Soil record field, represented as ((:key value) ...)."""
    if not isinstance(node, list):
        return None
    for item in node:
        if (
            isinstance(item, list)
            and len(item) == 2
            and isinstance(item[0], Keyword)
            and str(item[0]) == name
        ):
            return item[1]
    return None


def walk_lists(node: object) -> Iterator[list[object]]:
    if isinstance(node, list):
        yield node
        for child in node:
            yield from walk_lists(child)
