"""Installation package integrity verification."""

import hashlib
import os
import stat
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


def _validate_component_id(component_id: object) -> None:
    """Validate a package component identifier."""

    if not isinstance(component_id, str) or not component_id.strip():
        raise ValueError("Package component_id cannot be empty.")


def _validate_sha256(value: object, field_name: str) -> str:
    """Validate and normalize a SHA-256 checksum."""

    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string.")

    normalized = value.strip().lower()

    if len(normalized) != 64:
        raise ValueError(
            f"{field_name} must contain exactly 64 hexadecimal characters."
        )

    if any(character not in "0123456789abcdef" for character in normalized):
        raise ValueError(f"{field_name} is not a valid SHA-256 checksum.")

    return normalized


def _validate_size(value: object, field_name: str) -> None:
    """Validate a nonnegative byte count."""

    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 0
    ):
        raise ValueError(
            f"{field_name} must be a non-negative integer."
        )


def _is_reparse_point(file_info: os.stat_result) -> bool:
    """Identify Windows reparse points as well as ordinary symbolic links."""

    attribute = getattr(file_info, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

    return bool(attribute & reparse_flag)



def _file_identity(info: os.stat_result) -> tuple[int, ...]:
    """Return stable file identity fields without comparing permission bits."""

    return (
        info.st_dev,
        info.st_ino,
        stat.S_IFMT(info.st_mode),
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
        getattr(info, "st_file_attributes", 0),
    )



def _validate_regular_file_info(
    file_info: os.stat_result,
    *,
    description: str,
) -> None:
    """Reject non-regular files and reparse points."""

    if stat.S_ISLNK(file_info.st_mode) or _is_reparse_point(file_info):
        raise ValueError(
            f"{description} must not be a symbolic link or reparse point."
        )

    if not stat.S_ISREG(file_info.st_mode):
        raise ValueError(f"{description} is not a regular file.")


def _hash_regular_file(path: Path) -> tuple[str, int]:
    """Hash a regular file while checking its identity throughout reading."""

    try:
        initial_info = path.lstat()
    except FileNotFoundError:
        raise

    _validate_regular_file_info(
        initial_info,
        description="Installation package",
    )

    flags = os.O_RDONLY

    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY

    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW

    file_descriptor = os.open(path, flags)

    try:
        opened_info = os.fstat(file_descriptor)

        _validate_regular_file_info(
            opened_info,
            description="Opened installation package",
        )

        initial_identity = _file_identity(initial_info)

        if _file_identity(opened_info) != initial_identity:
            raise ValueError(
                "Installation package changed while it was being opened."
            )

        digest = hashlib.sha256()
        actual_size = 0

        with os.fdopen(
            file_descriptor,
            "rb",
            closefd=False,
        ) as package_file:
            while chunk := package_file.read(1024 * 1024):
                digest.update(chunk)
                actual_size += len(chunk)

        final_descriptor_info = os.fstat(file_descriptor)

        if _file_identity(final_descriptor_info) != initial_identity:
            raise ValueError(
                "Installation package changed while it was being verified."
            )

        try:
            final_path_info = path.lstat()
        except FileNotFoundError as error:
            raise ValueError(
                "Installation package was removed during verification."
            ) from error

        _validate_regular_file_info(
            final_path_info,
            description="Installation package",
        )

        if _file_identity(final_path_info) != initial_identity:
            raise ValueError(
                "Installation package was replaced during verification."
            )

        if actual_size != final_descriptor_info.st_size:
            raise ValueError(
                "Installation package size changed during verification."
            )

        return digest.hexdigest(), actual_size

    finally:
        os.close(file_descriptor)


def verify_package(artifact: PackageArtifact) -> VerifiedPackage:
    """Verify a package's existence, size, and SHA-256 checksum."""

    if not isinstance(artifact, PackageArtifact):
        raise TypeError("A PackageArtifact is required.")

    _validate_component_id(artifact.component_id)

    if not isinstance(artifact.path, Path):
        raise TypeError("Package path must be a pathlib.Path.")

    expected_hash = _validate_sha256(
        artifact.expected_sha256,
        "Expected SHA-256 checksum",
    )

    if artifact.expected_size_bytes is not None:
        _validate_size(
            artifact.expected_size_bytes,
            "Expected package size",
        )

    path = artifact.path.expanduser()

    if path.is_symlink():
        raise ValueError(
            "Symbolic-link installation packages are not accepted."
        )

    if not path.exists():
        raise FileNotFoundError(
            f"Installation package not found: {path}"
        )

    if not path.is_file():
        raise ValueError(
            f"Installation package is not a file: {path}"
        )

    actual_hash, actual_size = _hash_regular_file(path)

    if (
        artifact.expected_size_bytes is not None
        and actual_size != artifact.expected_size_bytes
    ):
        raise ValueError(
            "Installation package size does not match the expected size."
        )

    if actual_hash != expected_hash:
        raise ValueError(
            "Installation package SHA-256 checksum does not match."
        )

    return VerifiedPackage(
        component_id=artifact.component_id,
        path=path.resolve(),
        sha256=actual_hash,
        size_bytes=actual_size,
    )


def verify_existing_package(package: VerifiedPackage) -> None:
    """Recheck a previously verified package before execution."""

    if not isinstance(package, VerifiedPackage):
        raise TypeError("A verified package is required.")

    _validate_component_id(package.component_id)

    if not isinstance(package.path, Path):
        raise TypeError("Verified package path must be a pathlib.Path.")

    if not package.path.is_absolute():
        raise ValueError("Verified package path must be absolute.")

    expected_hash = _validate_sha256(
        package.sha256,
        "Verified package SHA-256 checksum",
    )
    _validate_size(package.size_bytes, "Verified package size")

    if package.path.is_symlink():
        raise ValueError(
            "Verified package must not be a symbolic link."
        )

    if not package.path.exists():
        raise FileNotFoundError(
            "Previously verified installation package is missing."
        )

    if not package.path.is_file():
        raise ValueError(
            "Previously verified installation package is not a file."
        )

    actual_hash, actual_size = _hash_regular_file(package.path)

    if actual_size != package.size_bytes or actual_hash != expected_hash:
        raise ValueError(
            "Installation package changed after integrity verification."
        )
