"""Strict numeric version parsing and comparison."""

import re

_VERSION_PATTERN = re.compile(r"^\d+(?:\.\d+)*$")


def version_parts(version: str) -> tuple[int, ...]:
    """Parse a complete dotted numeric version."""

    if not isinstance(version, str):
        raise TypeError("Version must be a string.")

    normalized = version.strip()

    if not normalized or _VERSION_PATTERN.fullmatch(normalized) is None:
        raise ValueError("Version must contain only dotted numeric components.")

    return tuple(int(part) for part in normalized.split("."))


def compare_versions(left: str, right: str) -> int:
    """Compare dotted numeric versions, treating missing trailing zeros equally."""

    left_parts = version_parts(left)
    right_parts = version_parts(right)

    width = max(len(left_parts), len(right_parts))
    left_padded = left_parts + (0,) * (width - len(left_parts))
    right_padded = right_parts + (0,) * (width - len(right_parts))

    if left_padded < right_padded:
        return -1

    if left_padded > right_padded:
        return 1

    return 0


def version_satisfies_minimum(version: str, minimum: str) -> bool:
    """Return whether a numeric version meets a minimum version."""

    return compare_versions(version, minimum) >= 0
