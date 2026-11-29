"""Installation package integrity verification."""

import hashlib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PackageArtifact:
    """Expected properties of an installation package."""

    component_id: str
    path: Path
    expected_sha256: str
    expected_size_bytes: int | None = None


@dataclass(frozen=True)
class VerifiedPackage:
    """A package that has passed integrity verification."""

    component_id: str
    path: Path
    sha256: str
    size_bytes: int


def verify_package(
    artifact: PackageArtifact,
) -> VerifiedPackage:
    """Verify a package's existence, size, and SHA-256 checksum."""

    if not artifact.component_id.strip():
        raise ValueError("Package component_id cannot be empty.")

    expected_hash = artifact.expected_sha256.strip().lower()

    if len(expected_hash) != 64:
        raise ValueError("Expected SHA-256 checksum must contain 64 characters.")

    if any(character not in "0123456789abcdef" for character in expected_hash):
        raise ValueError("Expected SHA-256 checksum is invalid.")

    if artifact.expected_size_bytes is not None and artifact.expected_size_bytes < 0:
        raise ValueError("Expected package size cannot be negative.")

    path = artifact.path.expanduser()

    if not path.exists():
        raise FileNotFoundError(f"Installation package not found: {path}")

    if not path.is_file():
        raise ValueError(f"Installation package is not a file: {path}")

    digest = hashlib.sha256()
    actual_size = 0

    with path.open("rb") as package_file:
        while chunk := package_file.read(1024 * 1024):
            digest.update(chunk)
            actual_size += len(chunk)

    actual_hash = digest.hexdigest()

    if artifact.expected_size_bytes is not None and actual_size != artifact.expected_size_bytes:
        raise ValueError("Installation package size does not match the expected size.")

    if actual_hash != expected_hash:
        raise ValueError("Installation package SHA-256 checksum does not match.")

    return VerifiedPackage(
        component_id=artifact.component_id,
        path=path.resolve(),
        sha256=actual_hash,
        size_bytes=actual_size,
    )
