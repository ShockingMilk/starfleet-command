"""Safe acquisition and verification of installation packages."""

import hashlib
import math
import os
import re
import ssl
import tempfile
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from starfleet.environment.installation.artifacts import (
    PackageArtifact,
    VerifiedPackage,
    verify_package,
)
from starfleet.environment.storage.assessment import (
    DEFAULT_SAFETY_RESERVE_BYTES,
    assess_storage,
)

DEFAULT_MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 30
DEFAULT_CHUNK_SIZE = 1024 * 1024


@dataclass(frozen=True)
class DownloadSpec:
    """Trusted metadata describing one package to download."""

    component_id: str
    url: str
    filename: str
    expected_sha256: str
    expected_size_bytes: int | None = None
    max_size_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES


@dataclass(frozen=True)
class DownloadRecord:
    """Result of a package download attempt."""

    component_id: str
    status: str
    source_host: str
    filename: str
    path: str | None
    sha256: str | None
    size_bytes: int | None
    message: str


@dataclass(frozen=True)
class DownloadResult:
    """Successful download and its verification record."""

    record: DownloadRecord
    artifact: PackageArtifact
    verified_package: VerifiedPackage


class DownloadOpener(Protocol):
    """Minimal interface required from a URL opener."""

    def open(self, request, timeout: float):
        """Open a request and return a readable response."""


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject redirects so downloads cannot change hosts implicitly."""

    def redirect_request(
        self,
        request,
        response,
        code,
        message,
        headers,
        new_url,
    ):
        return None


def _normalize_allowed_hosts(
    allowed_hosts: set[str] | frozenset[str],
) -> set[str]:
    """Validate and normalize the configured host allowlist."""

    if not isinstance(allowed_hosts, (set, frozenset)):
        raise TypeError("Allowed download hosts must be a set or frozenset.")

    normalized: set[str] = set()

    for allowed_host in allowed_hosts:
        if not isinstance(allowed_host, str) or not allowed_host.strip():
            raise ValueError("Allowed download hosts must be nonempty strings.")

        candidate = allowed_host.strip()

        if any(character in candidate for character in "/?#@"):
            raise ValueError("Allowed download hosts must contain hostnames only.")

        parsed = urllib.parse.urlsplit(f"//{candidate}")

        if (
            not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.port is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("An allowed download host is malformed.")

        normalized.add(parsed.hostname.casefold().rstrip("."))

    if not normalized:
        raise ValueError("At least one allowed download host is required.")

    return normalized


def _validate_https_url(url: str) -> tuple[str, urllib.parse.SplitResult]:
    """Validate a standard-port HTTPS URL and return its normalized host."""

    if not isinstance(url, str) or not url.strip():
        raise ValueError("Download URL must be a nonempty string.")

    parsed = urllib.parse.urlsplit(url)

    if parsed.scheme.casefold() != "https":
        raise ValueError("Installation packages must use HTTPS.")

    if not parsed.hostname:
        raise ValueError("Download URL must include a hostname.")

    if parsed.username or parsed.password:
        raise ValueError("Download URLs must not contain embedded credentials.")

    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError("Download URL contains an invalid port.") from error

    if port not in (None, 443):
        raise ValueError("Download URL must use the standard HTTPS port.")

    if parsed.fragment:
        raise ValueError("Download URL must not contain a fragment.")

    return parsed.hostname.casefold().rstrip("."), parsed


def validate_download_spec(
    spec: DownloadSpec,
    allowed_hosts: set[str] | frozenset[str],
) -> str:
    """Validate package metadata and return its normalized source host."""

    if not isinstance(spec, DownloadSpec):
        raise TypeError("Package specification must be a DownloadSpec.")

    if not isinstance(spec.component_id, str) or not spec.component_id.strip():
        raise ValueError("Package component_id cannot be empty.")

    if not isinstance(spec.filename, str) or not spec.filename.strip():
        raise ValueError("Package filename cannot be empty.")

    if Path(spec.filename).name != spec.filename:
        raise ValueError("Package filename must not contain a directory path.")

    if not re.fullmatch(r"[A-Za-z0-9._-]+", spec.filename):
        raise ValueError("Package filename contains unsupported characters.")

    if (
        spec.expected_size_bytes is not None
        and (
            isinstance(spec.expected_size_bytes, bool)
            or not isinstance(spec.expected_size_bytes, int)
            or spec.expected_size_bytes < 0
        )
    ):
        raise ValueError("Expected package size must be a nonnegative integer.")

    if (
        isinstance(spec.max_size_bytes, bool)
        or not isinstance(spec.max_size_bytes, int)
        or spec.max_size_bytes <= 0
    ):
        raise ValueError("Maximum download size must be a positive integer.")

    if (
        spec.expected_size_bytes is not None
        and spec.expected_size_bytes > spec.max_size_bytes
    ):
        raise ValueError("Expected package size exceeds the configured maximum.")

    if not isinstance(spec.expected_sha256, str):
        raise ValueError("Expected SHA-256 checksum is invalid.")

    expected_hash = spec.expected_sha256.strip().lower()

    if not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
        raise ValueError("Expected SHA-256 checksum is invalid.")

    source_host, _ = _validate_https_url(spec.url)
    normalized_allowed_hosts = _normalize_allowed_hosts(allowed_hosts)

    if source_host not in normalized_allowed_hosts:
        raise ValueError(f"Download host is not approved: {source_host}")

    return source_host


def _create_default_opener() -> DownloadOpener:
    """Create an HTTPS opener that rejects redirects."""

    context = ssl.create_default_context()

    return urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=context),
        NoRedirectHandler(),
    )


def _file_identity(path: Path) -> tuple[int, int]:
    """Return the device and inode identity of a regular file."""

    file_stat = path.stat()

    if not os.path.isfile(path):
        raise OSError("Promoted package is not a regular file.")

    return file_stat.st_dev, file_stat.st_ino


def _remove_if_same_file(
    path: Path,
    expected_identity: tuple[int, int] | None,
) -> None:
    """Remove a path only if it still refers to the file created here."""

    if expected_identity is None:
        return

    try:
        if _file_identity(path) == expected_identity:
            path.unlink(missing_ok=True)
    except FileNotFoundError:
        return
    except OSError:
        # Cleanup must not hide the original download or verification error.
        return


def download_package(
    spec: DownloadSpec,
    destination: Path,
    allowed_hosts: set[str] | frozenset[str],
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    safety_reserve_bytes: int = DEFAULT_SAFETY_RESERVE_BYTES,
    opener: DownloadOpener | None = None,
) -> DownloadResult:
    """Download, verify, and atomically promote one installation package."""

    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError("Download timeout must be a finite number greater than zero.")

    if (
        isinstance(chunk_size, bool)
        or not isinstance(chunk_size, int)
        or chunk_size <= 0
    ):
        raise ValueError("Download chunk size must be a positive integer.")

    if (
        isinstance(safety_reserve_bytes, bool)
        or not isinstance(safety_reserve_bytes, int)
        or safety_reserve_bytes < 0
    ):
        raise ValueError("Safety reserve must be a nonnegative integer.")

    if not isinstance(destination, Path):
        raise TypeError("Download destination must be a Path.")

    source_host = validate_download_spec(spec, allowed_hosts)
    destination = destination.expanduser().resolve(strict=False)

    required_bytes = (
        spec.expected_size_bytes
        if spec.expected_size_bytes is not None
        else spec.max_size_bytes
    )

    storage = assess_storage(
        target_path=destination,
        required_bytes=required_bytes,
        safety_reserve_bytes=safety_reserve_bytes,
    )

    if not storage.sufficient_space:
        raise OSError(
            "Insufficient storage for the package download. "
            "Choose another destination or free up space."
        )

    destination.mkdir(parents=True, exist_ok=True)
    destination = destination.resolve(strict=True)

    if not destination.is_dir():
        raise NotADirectoryError(
            f"Download destination is not a directory: {destination}"
        )

    target_path = destination / spec.filename

    if target_path.exists() or target_path.is_symlink():
        raise FileExistsError(
            f"Refusing to overwrite an existing package: {target_path}"
        )

    request = urllib.request.Request(
        spec.url,
        headers={
            "User-Agent": "StarfleetCommand-PackageManager/1.0",
            "Accept": "application/octet-stream",
        },
        method="GET",
    )

    active_opener = opener or _create_default_opener()
    temporary_path: Path | None = None
    promoted_identity: tuple[int, int] | None = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=".starfleet-download-",
            suffix=".tmp",
            dir=destination,
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)

            with active_opener.open(request, timeout=float(timeout)) as response:
                response_url = response.geturl()
                response_host, _ = _validate_https_url(response_url)

                if response_host != source_host:
                    raise ValueError(
                        "Download response came from an unexpected source."
                    )

                content_length = response.headers.get("Content-Length")

                if content_length is not None:
                    try:
                        declared_size = int(content_length)
                    except (TypeError, ValueError) as error:
                        raise ValueError(
                            "Download server returned an invalid content length."
                        ) from error

                    if declared_size < 0 or declared_size > spec.max_size_bytes:
                        raise ValueError(
                            "Download exceeds the configured size limit."
                        )

                    if (
                        spec.expected_size_bytes is not None
                        and declared_size != spec.expected_size_bytes
                    ):
                        raise ValueError(
                            "Download server content length does not match "
                            "the expected package size."
                        )

                digest = hashlib.sha256()
                actual_size = 0

                while chunk := response.read(chunk_size):
                    if not isinstance(chunk, bytes):
                        raise ValueError(
                            "Download server returned an invalid data chunk."
                        )

                    actual_size += len(chunk)

                    if actual_size > spec.max_size_bytes:
                        raise ValueError(
                            "Download exceeded the configured size limit."
                        )

                    temporary_file.write(chunk)
                    digest.update(chunk)

        if (
            spec.expected_size_bytes is not None
            and actual_size != spec.expected_size_bytes
        ):
            raise ValueError(
                "Downloaded package size does not match the expected size."
            )

        actual_hash = digest.hexdigest()

        if actual_hash != spec.expected_sha256.strip().lower():
            raise ValueError(
                "Downloaded package SHA-256 checksum does not match."
            )

        artifact = PackageArtifact(
            component_id=spec.component_id,
            path=temporary_path,
            expected_sha256=spec.expected_sha256,
            expected_size_bytes=spec.expected_size_bytes,
        )

        verify_package(artifact)

        # Capture the temporary file identity before promotion. If final
        # verification fails, cleanup only removes this exact promoted file.
        promoted_identity = _file_identity(temporary_path)

        # Hard-link creation is atomic and fails if the target already exists.
        # It does not silently replace another process's package.
        os.link(temporary_path, target_path)

        temporary_path.unlink()
        temporary_path = None

        final_artifact = PackageArtifact(
            component_id=spec.component_id,
            path=target_path,
            expected_sha256=spec.expected_sha256,
            expected_size_bytes=spec.expected_size_bytes,
        )

        final_verified_package = verify_package(final_artifact)

        record = DownloadRecord(
            component_id=spec.component_id,
            status="downloaded",
            source_host=source_host,
            filename=spec.filename,
            path=str(target_path.resolve()),
            sha256=final_verified_package.sha256,
            size_bytes=final_verified_package.size_bytes,
            message="Package downloaded and integrity verified.",
        )

        return DownloadResult(
            record=record,
            artifact=final_artifact,
            verified_package=final_verified_package,
        )

    except Exception:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

        _remove_if_same_file(target_path, promoted_identity)
        raise
