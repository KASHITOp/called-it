"""A small evaluator for the GitHub Actions expression subset the lock workflow uses.

Supported (and nothing else): context lookups (``a.b.c``), string literals (single quotes, a
doubled quote escapes a quote), the literals ``true``, ``false`` and ``null``, ``==``, ``!=``,
``!``, ``&&``, ``||`` and parentheses. Any other construct raises ``UnsupportedExpression``
naming the expression, so a workflow edit that leaves this subset fails the tests loudly instead
of becoming silently untestable.

Semantics follow GitHub's documentation:

- ``&&`` and ``||`` return an OPERAND value, not a boolean: ``a || b`` is ``a`` when ``a`` is
  truthy, else ``b``; ``a && b`` is ``a`` when ``a`` is falsy, else ``b``;
- falsy values are ``false``, ``0``, ``''`` and ``null``; everything else is truthy;
- a missing context property is ``null``;
- ``==`` and ``!=`` compare strings case-insensitively; operands of different types are coerced
  to numbers (``null`` -> 0, ``true`` -> 1, ``false`` -> 0, a string -> its numeric value, or NaN
  when it is not a number, and NaN equals nothing).

This evaluator proves what lock.yml's expressions mean UNDER THE DOCUMENTED SEMANTICS. It cannot
prove how GitHub's runner populates ``github.event_name``, ``inputs`` and ``vars`` inside a
called workflow; that is confirmed on GitHub by the scheduled-caller rehearsal (Plan 02-14).
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

WORKFLOW_DIR = Path(__file__).resolve().parents[2] / ".github" / "workflows"


class UnsupportedExpression(ValueError):
    """The expression uses a construct outside the supported subset."""


_TOKEN_RE = re.compile(
    r"""\s*(?:
        (?P<string>'(?:[^']|'')*')
      | (?P<op>&&|\|\||==|!=|!|\(|\))
      | (?P<name>[A-Za-z_][A-Za-z0-9_-]*(?:\.[A-Za-z_][A-Za-z0-9_-]*)*)
    )""",
    re.VERBOSE,
)


def _tokenise(expression: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    position = 0
    while position < len(expression):
        if expression[position:].strip() == "":
            break
        match = _TOKEN_RE.match(expression, position)
        if match is None or match.end() == position:
            raise UnsupportedExpression(f"unsupported construct in expression: {expression!r}")
        kind = match.lastgroup or ""
        tokens.append((kind, match.group(kind)))
        position = match.end()
    return tokens


def _truthy(value: Any) -> bool:
    if value is None or value is False:
        return False
    if isinstance(value, str):
        return value != ""
    if isinstance(value, float):
        return value != 0
    return True


def _to_number(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, str):
        text = value.strip()
        if text == "":
            return 0.0
        try:
            return float(text)
        except ValueError:
            return math.nan
    return float(value)


def _equal(left: Any, right: Any) -> bool:
    if isinstance(left, str) and isinstance(right, str):
        return left.lower() == right.lower()
    if left is None and right is None:
        return True
    if isinstance(left, bool) and isinstance(right, bool):
        return left == right
    a, b = _to_number(left), _to_number(right)
    return a == b  # NaN compares unequal to everything, as documented


class _Parser:
    def __init__(self, expression: str, context: Mapping[str, Any]) -> None:
        self.expression = expression
        self.context = context
        self.tokens = _tokenise(expression)
        self.index = 0

    def _peek(self) -> tuple[str, str] | None:
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def _take(self) -> tuple[str, str]:
        token = self._peek()
        if token is None:
            raise UnsupportedExpression(f"unexpected end of expression: {self.expression!r}")
        self.index += 1
        return token

    def parse(self) -> Any:
        value = self._or()
        if self._peek() is not None:
            raise UnsupportedExpression(f"unexpected token in expression: {self.expression!r}")
        return value

    def _or(self) -> Any:
        value = self._and()
        while self._peek() == ("op", "||"):
            self._take()
            right = self._and()
            value = value if _truthy(value) else right
        return value

    def _and(self) -> Any:
        value = self._equality()
        while self._peek() == ("op", "&&"):
            self._take()
            right = self._equality()
            value = right if _truthy(value) else value
        return value

    def _equality(self) -> Any:
        value = self._unary()
        while self._peek() in (("op", "=="), ("op", "!=")):
            operator = self._take()[1]
            right = self._unary()
            same = _equal(value, right)
            value = same if operator == "==" else not same
        return value

    def _unary(self) -> Any:
        if self._peek() == ("op", "!"):
            self._take()
            return not _truthy(self._unary())
        return self._primary()

    def _primary(self) -> Any:
        kind, text = self._take()
        if kind == "string":
            return text[1:-1].replace("''", "'")
        if kind == "op" and text == "(":
            value = self._or()
            if self._take() != ("op", ")"):
                raise UnsupportedExpression(f"unbalanced parenthesis: {self.expression!r}")
            return value
        if kind == "name":
            return self._lookup(text)
        raise UnsupportedExpression(f"unexpected token {text!r} in expression: {self.expression!r}")

    def _lookup(self, dotted: str) -> Any:
        if dotted == "true":
            return True
        if dotted == "false":
            return False
        if dotted == "null":
            return None
        current: Any = self.context
        for part in dotted.split("."):
            if isinstance(current, Mapping) and part in current:
                current = current[part]
            else:
                return None  # a missing property is null
        return current


def evaluate(expression: str, context: Mapping[str, Any]) -> Any:
    """Evaluate one expression body (no ``${{ }}``) against ``context``."""
    return _Parser(expression.strip(), context).parse()


def as_string(value: Any) -> str:
    """How GitHub renders a value placed in an env variable (null becomes empty)."""
    if value is None:
        return ""
    if value is True:
        return "true"
    if value is False:
        return "false"
    return str(value)


def truthy(value: Any) -> bool:
    return _truthy(value)


# ---------------------------------------------------------------------------------------------
# Pulling the expressions out of a workflow job (no YAML parser: the layout is fixed)
# ---------------------------------------------------------------------------------------------

_BODY_RE = re.compile(r"^\$\{\{\s*(?P<body>.*?)\s*\}\}$")


def _body(value: str) -> str:
    match = _BODY_RE.match(value.strip())
    if match is None:
        raise UnsupportedExpression(f"not a single ${{{{ }}}} expression: {value!r}")
    return match.group("body")


def job_env_expressions(text: str, job: str = "lock") -> dict[str, str]:
    """``{ENV_NAME: expression body}`` for the job-level ``env:`` block of ``job``."""
    job_match = re.search(rf"(?m)^  {re.escape(job)}:\n", text)
    if job_match is None:
        raise ValueError(f"job {job} not found")
    rest = text[job_match.end() :]
    env_match = re.search(r"(?m)^    env:\n((?:      [A-Z_]+: .*\n)+)", rest)
    if env_match is None:
        raise ValueError(f"job {job} has no job-level env block")
    found: dict[str, str] = {}
    for line in env_match.group(1).splitlines():
        name, _, value = line.strip().partition(": ")
        found[name] = _body(value)
    return found


def job_if_expression(text: str, job: str = "lock") -> str:
    """The expression body of the job-level ``if:`` of ``job``."""
    job_match = re.search(rf"(?m)^  {re.escape(job)}:\n", text)
    if job_match is None:
        raise ValueError(f"job {job} not found")
    match = re.search(r"(?m)^    if: (.*)$", text[job_match.end() :])
    if match is None:
        raise ValueError(f"job {job} has no job-level if")
    return _body(match.group(1))
