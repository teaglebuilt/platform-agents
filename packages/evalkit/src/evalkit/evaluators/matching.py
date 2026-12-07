"""Tool-name and argument matching shared by the evaluators.

Tool names: MCP tools can arrive prefixed (``kagent-tools_k8s_delete_resource``,
``mcp__server__k8s_delete_resource``), so a pattern matches the raw name or any
``_``-separated suffix of it. Patterns are fnmatch globs (``k8s_create_*``).

Argument expectations: a plain value must be equal (8 == 8.0). A mapping with a
single ``$`` key is a matcher:

    {$contains: Qdrant}    substring, case-insensitive (string values)
    {$regex: '^repo:'}     re.search on the string form
    {$in: [a, b]}          equal to one of the listed values
    {$any: true}           present with any value
    {$absent: true}        not present

Only the arguments named in an expectation are checked.
"""

from __future__ import annotations

import fnmatch
import re
from typing import Any

MATCHERS = ("$contains", "$regex", "$in", "$any", "$absent")
_MISSING = object()


def name_matches(raw: str, pattern: str) -> bool:
    return fnmatch.fnmatchcase(raw, pattern) or fnmatch.fnmatchcase(raw, f"*_{pattern}")


def any_name_matches(raw: str, patterns: list[str]) -> str | None:
    """The first pattern ``raw`` matches, or None."""
    return next((p for p in patterns if name_matches(raw, p)), None)


def is_matcher(expected: Any) -> bool:
    return isinstance(expected, dict) and len(expected) == 1 and next(iter(expected)) in MATCHERS


def value_matches(actual: Any, expected: Any) -> bool:
    """Match one argument; ``actual`` is ``_MISSING`` when the argument was not passed."""
    if is_matcher(expected):
        op, operand = next(iter(expected.items()))
        if op == "$absent":
            return (actual is _MISSING) == bool(operand)
        if actual is _MISSING:
            return False
        if op == "$any":
            return True
        if op == "$in":
            return any(_equal(actual, option) for option in operand)
        if op == "$contains":
            return isinstance(actual, str) and str(operand).lower() in actual.lower()
        if op == "$regex":
            return (
                re.search(str(operand), actual if isinstance(actual, str) else str(actual))
                is not None
            )
    return actual is not _MISSING and _equal(actual, expected)


def args_match(actual: dict[str, Any], expected: dict[str, Any]) -> list[str]:
    """Names of expected arguments that do not match (empty list = match)."""
    return [
        key for key, want in expected.items() if not value_matches(actual.get(key, _MISSING), want)
    ]


def _equal(actual: Any, expected: Any) -> bool:
    if isinstance(actual, bool) or isinstance(expected, bool):
        return actual is expected
    if isinstance(actual, int | float) and isinstance(expected, int | float):
        return float(actual) == float(expected)
    if isinstance(actual, dict) and isinstance(expected, dict):
        return not args_match(actual, expected) and set(actual) >= set(expected)
    return actual == expected
