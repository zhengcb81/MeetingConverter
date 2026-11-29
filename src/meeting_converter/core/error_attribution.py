"""The safe, bounded representation of the project's exception chains."""

from __future__ import annotations

from .exceptions import MAX_CAUSE_TYPES, explicit_cause_types


def raw_cause_types(error: BaseException) -> list[str]:
    """Follow native chaining and report only distinct exception class names."""
    names: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen and len(names) < MAX_CAUSE_TYPES:
        seen.add(id(current))
        name = type(current).__name__
        if name not in names:
            names.append(name)
        following = current.__cause__
        if following is None and not current.__suppress_context__:
            following = current.__context__
        current = following
    return names


def cause_types(error: BaseException) -> list[str]:
    """Use a checked projected chain or the native causes after the outer class."""
    projected = explicit_cause_types(error)
    return projected if projected is not None else raw_cause_types(error)[1:]
