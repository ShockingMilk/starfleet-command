"""Safe acquisition and verification of installation packages."""

import hashlib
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
from starfleet.environment.storage.assessment import assess_storage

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


def validate_download_spec(
    spec: DownloadSpec,
    allowed_hosts: set[str] | frozenset[str],
) -> str:
    """Validate package metadata and return its normalized source host."""

    if not spec.component_id.strip():
        raise ValueError("Package component_id cannot be empty.")

    if not spec.filename.strip():
        raise ValueError("Package filename cannot be empty.")

    if Path(spec.filename).name != spec.filename:
        raise ValueError("Package filename must not contain a directory path.")

    if not re.fullmatch(r"[A-Za-z0-9._-]+", spec.filename):
        raise ValueError("Package filename contains unsupported characters.")

    if spec.expected_size_bytes is not None and spec.expected_size_bytes < 0:
        raise ValueError("Expected package size cannot be negative.")

    if spec.max_size_bytes <= 0:
        raise ValueError("Maximum download size must be greater than zero.")

    if spec.expected_size_bytes is not None and spec.expected_size_bytes > spec.max_size_bytes:
        raise ValueError("Expected package size exceeds the configured maximum.")

    expected_hash = spec.expected_sha256.strip().lower()

    if not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
        raise ValueError("Expected SHA-256 checksum is invalid.")

    parsed = urllib.parse.urlsplit(spec.url)

    if parsed.scheme.lower() != "https":
        raise ValueError("Installation packages must use HTTPS.")

    if not parsed.hostname:
        raise ValueError("Download URL must include a hostname.")

    if parsed.username or parsed.password:
        raise ValueError("Download URLs must not contain embedded credentials.")

    if parsed.port not in (None, 443):
        raise ValueError("Download URL must use the standard HTTPS port.")

    if parsed.fragment:
        raise ValueError("Download URL must not contain a fragment.")

    host = parsed.hostname.casefold().rstrip(".")

    normalized_allowed_hosts = {
        allowed_host.casefold().rstrip(".") for allowed_host in allowed_hosts
    }

    if host not in normalized_allowed_hosts:
        raise ValueError(f"Download host is not approved: {host}")

    return host


def _create_default_opener() -> DownloadOpener:
    """Create an HTTPS opener that rejects redirects."""

    context = ssl.create_default_context()

    return urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=context),
        NoRedirectHandler(),
    )


def download_package(
    spec: DownloadSpec,
    destination: Path,
    allowed_hosts: set[str] | frozenset[str],
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    opener: DownloadOpener | None = None,
) -> DownloadResult:
    """Download, verify, and atomically promote one installation package."""

    if timeout <= 0:
        raise ValueError("Download timeout must be greater than zero.")

    if chunk_size <= 0:
        raise ValueError("Download chunk size must be greater than zero.")

    source_host = validate_download_spec(spec, allowed_hosts)
    destination = Path(destination).expanduser()

    required_bytes = (
        spec.expected_size_bytes if spec.expected_size_bytes is not None else spec.max_size_bytes
    )

    storage = assess_storage(
        target_path=destination,
        required_bytes=required_bytes,
        safety_reserve_bytes=0,
    )

    if not storage.sufficient_space:
        raise OSError(
            "Insufficient storage for the package download. "
            "Choose another destination or free up space."
        )

    target_path = destination / spec.filename

    if target_path.exists():
        raise FileExistsError(f"Refusing to overwrite an existing package: {target_path}")

    request = urllib.request.Request(
        spec.url,
        headers={
            "User-Agent": "StarfleetCommand-PackageManager/1.0",
            "Accept": "application/octet-stream",
        },
        method="GET",
    )

    active_opener = opener or _create_default_opener()

    destination.mkdir(parents=True, exist_ok=True)

    temporary_path: Path | None = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=".starfleet-download-",
            suffix=".tmp",
            dir=destination,
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)

            with active_opener.open(request, timeout=timeout) as response:
                response_url = response.geturl()
                response_host = urllib.parse.urlsplit(response_url).hostname

                if (
                    not response_url.startswith("https://")
                    or not response_host
                    or response_host.casefold().rstrip(".") != source_host
                ):
                    raise ValueError("Download response came from an unexpected source.")

                content_length = response.headers.get("Content-Length")

                if content_length is not None:
                    try:
                        declared_size = int(content_length)
                    except ValueError as error:
                        raise ValueError(
                            "Download server returned an invalid content length."
                        ) from error

                    if declared_size < 0 or declared_size > spec.max_size_bytes:
                        raise ValueError("Download exceeds the configured size limit.")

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
                    actual_size += len(chunk)

                    if actual_size > spec.max_size_bytes:
                        raise ValueError("Download exceeded the configured size limit.")

                    temporary_file.write(chunk)
                    digest.update(chunk)

        if spec.expected_size_bytes is not None and actual_size != spec.expected_size_bytes:
            raise ValueError("Downloaded package size does not match the expected size.")

        actual_hash = digest.hexdigest()

        if actual_hash != spec.expected_sha256.strip().lower():
            raise ValueError("Downloaded package SHA-256 checksum does not match.")

        artifact = PackageArtifact(
            component_id=spec.component_id,
            path=temporary_path,
            expected_sha256=spec.expected_sha256,
            expected_size_bytes=spec.expected_size_bytes,
        )

        verify_package(artifact)

        # The temporary file and final destination are on the same filesystem.
        # os.replace provides an atomic promotion.
        os.replace(temporary_path, target_path)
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
        raise
