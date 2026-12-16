"""A deliberately small JSONPath subset: ``$``, ``.key``, ``['key']`` and ``[index]``."""

from __future__ import annotations

import re
from typing import Any

_TOKEN = re.compile(
    r"""\.(?P<name>[A-Za-z_][A-Za-z0-9_\-]*)
      | \[(?P<index>-?\d+)\]
      | \[(?P<quote>['"])(?P<key>.*?)(?P=quote)\]""",
    re.VERBOSE,
)


class JsonPathError(ValueError):
    pass


def parse(path: str) -> list[str | int]:
    """Split a path such as ``$.by_category['food']`` into ``['by_category', 'food']``."""
    if not path.startswith("$"):
        raise JsonPathError(f"JSON path must start with '$': {path!r}")
    parts: list[str | int] = []
    pos = 1
    while pos < len(path):
        match = _TOKEN.match(path, pos)
        if match is None:
            raise JsonPathError(f"cannot parse JSON path {path!r} at position {pos}")
        if match.group("name") is not None:
            parts.append(match.group("name"))
        elif match.group("index") is not None:
            parts.append(int(match.group("index")))
        else:
            parts.append(match.group("key"))
        pos = match.end()
    return parts


def resolve(document: Any, path: str) -> Any:
    """Return the value at ``path``; raise :class:`JsonPathError` if any step is missing."""
    current = document
    walked = "$"
    for part in parse(path):
        if isinstance(part, int):
            if not isinstance(current, list) or not -len(current) <= part < len(current):
                raise JsonPathError(f"{walked} has no index [{part}]")
            current = current[part]
            walked += f"[{part}]"
        else:
            if not isinstance(current, dict) or part not in current:
                raise JsonPathError(f"{walked} has no key {part!r}")
            current = current[part]
            walked += f".{part}"
    return current
