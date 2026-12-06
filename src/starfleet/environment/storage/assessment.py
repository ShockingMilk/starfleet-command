"""Storage capacity assessment."""

import os
import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

DEFAULT_SAFETY_RESERVE_BYTES = 2 * 1024**3


@dataclass(frozen=True)
class StorageAssessment:
    """Result of evaluating a proposed storage operation."""

    requested_path: str
    existing_path: str
    total_bytes: int
    free_bytes: int
    required_bytes: int
    safety_reserve_bytes: int
    sufficient_space: bool
    message: str
    additional_paths: tuple[str, ...] = ()
    purposes: tuple[str, ...] = ()


def _validate_byte_count(value: int, label: str) -> None:
    """Require a nonnegative integer byte count."""

    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{label} must be a nonnegative integer.")


def format_bytes(value: int) -> str:
    """Convert a byte count into a human-readable storage amount."""

    _validate_byte_count(value, "Storage size")

    units = ("B", "KiB", "MiB", "GiB", "TiB")
    amount = float(value)

    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"{amount:.2f} {unit}"

        amount /= 1024

    return f"{amount:.2f} TiB"


def _find_existing_directory(path: Path) -> Path:
    """Find the nearest existing directory for a proposed destination."""

    if not isinstance(path, Path):
        raise TypeError("Storage destination must be a Path.")

    candidate = path.expanduser().resolve(strict=False)

    while not candidate.exists():
        if candidate.parent == candidate:
            raise FileNotFoundError(
                f"No existing parent directory found for {path}."
            )

        candidate = candidate.parent

    if not candidate.is_dir():
        raise NotADirectoryError(
            f"Storage destination or its existing ancestor is not a directory: "
            f"{candidate}"
        )

    return candidate


def _build_assessment(
    *,
    requested_path: Path,
    existing_path: Path,
    required_bytes: int,
    safety_reserve_bytes: int,
    additional_paths: tuple[Path, ...] = (),
    purposes: tuple[str, ...] = (),
) -> StorageAssessment:
    """Build an assessment using an already-resolved existing directory."""

    usage = shutil.disk_usage(existing_path)

    for field_name in ("total", "used", "free"):
        value = getattr(usage, field_name, None)

        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < 0
        ):
            raise OSError(
                f"Filesystem returned an invalid {field_name} byte count."
            )

    if usage.used > usage.total or usage.free > usage.total:
        raise OSError("Filesystem returned inconsistent capacity information.")

    available_requirement = required_bytes + safety_reserve_bytes
    sufficient_space = usage.free >= available_requirement

    if sufficient_space:
        remaining = usage.free - available_requirement
        message = (
            f"Sufficient space available. {format_bytes(remaining)} "
            f"will remain above the safety reserve."
        )
    else:
        shortage = available_requirement - usage.free
        message = (
            f"Insufficient space. An additional {format_bytes(shortage)} "
            f"is required."
        )

    return StorageAssessment(
        requested_path=str(requested_path),
        existing_path=str(existing_path),
        total_bytes=usage.total,
        free_bytes=usage.free,
        required_bytes=required_bytes,
        safety_reserve_bytes=safety_reserve_bytes,
        sufficient_space=sufficient_space,
        message=message,
        additional_paths=tuple(str(path) for path in additional_paths),
        purposes=purposes,
    )


def assess_storage(
    target_path: Path,
    required_bytes: int,
    safety_reserve_bytes: int = DEFAULT_SAFETY_RESERVE_BYTES,
) -> StorageAssessment:
    """Assess whether a destination has sufficient available storage."""

    _validate_byte_count(required_bytes, "Required storage")
    _validate_byte_count(safety_reserve_bytes, "Safety reserve")

    existing_path = _find_existing_directory(target_path)
    resolved_target = target_path.expanduser().resolve(strict=False)

    return _build_assessment(
        requested_path=resolved_target,
        existing_path=existing_path,
        required_bytes=required_bytes,
        safety_reserve_bytes=safety_reserve_bytes,
    )


def assess_storage_requirements(
    requirements: Iterable[tuple[Path, int, str]],
    safety_reserve_bytes: int = DEFAULT_SAFETY_RESERVE_BYTES,
) -> dict[str, StorageAssessment]:
    """Assess multiple storage requirements, combining those on one filesystem.

    Each requirement is a tuple of:
        (destination_path, required_bytes, purpose)

    Requirements that resolve to the same filesystem share one assessment.
    The returned dictionary maps each purpose to its filesystem assessment.
    Multiple purposes on the same filesystem intentionally reference the same
    StorageAssessment instance, whose required_bytes includes their combined
    requirement.
    """

    _validate_byte_count(safety_reserve_bytes, "Safety reserve")

    grouped: dict[int, list[tuple[Path, Path, int, str]]] = {}
    seen_purposes: set[str] = set()

    for requirement in requirements:
        if not isinstance(requirement, tuple) or len(requirement) != 3:
            raise ValueError(
                "Each storage requirement must contain a path, byte count, "
                "and purpose."
            )

        requested_path, required_bytes, purpose = requirement

        if not isinstance(requested_path, Path):
            raise TypeError("Storage destination must be a Path.")

        _validate_byte_count(required_bytes, "Required storage")

        if not isinstance(purpose, str) or not purpose.strip():
            raise ValueError("Storage requirement purpose cannot be empty.")

        purpose = purpose.strip()

        if purpose in seen_purposes:
            raise ValueError(f"Duplicate storage requirement purpose: {purpose}")

        seen_purposes.add(purpose)

        resolved_path = requested_path.expanduser().resolve(strict=False)
        existing_path = _find_existing_directory(resolved_path)
        device_id = os.stat(existing_path).st_dev

        grouped.setdefault(device_id, []).append(
            (resolved_path, existing_path, required_bytes, purpose)
        )

    assessments: dict[str, StorageAssessment] = {}

    for entries in grouped.values():
        primary_path, existing_path, _, _ = entries[0]
        required_total = sum(entry[2] for entry in entries)
        additional_paths = tuple(entry[0] for entry in entries[1:])
        purposes = tuple(entry[3] for entry in entries)

        assessment = _build_assessment(
            requested_path=primary_path,
            existing_path=existing_path,
            required_bytes=required_total,
            safety_reserve_bytes=safety_reserve_bytes,
            additional_paths=additional_paths,
            purposes=purposes,
        )

        for _, _, _, purpose in entries:
            assessments[purpose] = assessment

    return assessments
