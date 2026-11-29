"""Storage capacity assessment."""

import shutil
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


def format_bytes(value: int) -> str:
    """Convert a byte count into a human-readable storage amount."""

    if value < 0:
        raise ValueError("Storage size cannot be negative.")

    units = ("B", "KiB", "MiB", "GiB", "TiB")
    amount = float(value)

    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"{amount:.2f} {unit}"

        amount /= 1024

    return f"{amount:.2f} TiB"


def _find_existing_directory(path: Path) -> Path:
    """Find the nearest existing directory for a proposed destination."""

    candidate = path.expanduser().resolve()

    while not candidate.exists():
        if candidate.parent == candidate:
            raise FileNotFoundError(f"No existing parent directory found for {path}.")

        candidate = candidate.parent

    if candidate.is_file():
        candidate = candidate.parent

    return candidate


def assess_storage(
    target_path: Path,
    required_bytes: int,
    safety_reserve_bytes: int = DEFAULT_SAFETY_RESERVE_BYTES,
) -> StorageAssessment:
    """Assess whether a destination has sufficient available storage."""

    if required_bytes < 0:
        raise ValueError("Required storage cannot be negative.")

    if safety_reserve_bytes < 0:
        raise ValueError("Safety reserve cannot be negative.")

    existing_path = _find_existing_directory(target_path)
    usage = shutil.disk_usage(existing_path)

    available_requirement = required_bytes + safety_reserve_bytes
    sufficient_space = usage.free >= available_requirement

    if sufficient_space:
        message = (
            f"Sufficient space available. "
            f"{format_bytes(usage.free - available_requirement)} "
            f"will remain above the safety reserve."
        )
    else:
        shortage = available_requirement - usage.free

        message = f"Insufficient space. An additional {format_bytes(shortage)} is required."

    return StorageAssessment(
        requested_path=str(target_path),
        existing_path=str(existing_path),
        total_bytes=usage.total,
        free_bytes=usage.free,
        required_bytes=required_bytes,
        safety_reserve_bytes=safety_reserve_bytes,
        sufficient_space=sufficient_space,
        message=message,
    )
