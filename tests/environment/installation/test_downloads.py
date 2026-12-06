"""Tests for safe installation package downloads."""

import hashlib
import io
from collections import namedtuple

import pytest

import starfleet.environment.installation.downloads as downloads
from starfleet.environment.installation.downloads import (
    DownloadSpec,
    download_package,
    validate_download_spec,
)

DiskUsage = namedtuple("DiskUsage", ("total", "used", "free"))


@pytest.mark.parametrize(
    "timeout",
    [True, False, 0, -1, float("nan"), float("inf"), float("-inf")],
)
def test_download_rejects_invalid_timeout_values(
    tmp_path,
    timeout,
):
    with pytest.raises(ValueError, match="timeout"):
        download_package(
            create_spec(),
            tmp_path,
            {"packages.example.com"},
            timeout=timeout,
        )


@pytest.mark.parametrize("chunk_size", [True, False, 0, -1, 1.5])
def test_download_rejects_invalid_chunk_sizes(
    tmp_path,
    chunk_size,
):
    with pytest.raises(ValueError, match="chunk size"):
        download_package(
            create_spec(),
            tmp_path,
            {"packages.example.com"},
            chunk_size=chunk_size,
        )


@pytest.mark.parametrize(
    "allowed_hosts",
    [
        "packages.example.com",
        [],
        {"", "packages.example.com"},
        {"https://packages.example.com/path"},
        {"packages.example.com:8443"},
    ],
)
def test_download_rejects_invalid_host_allowlists(allowed_hosts):
    with pytest.raises((TypeError, ValueError)):
        validate_download_spec(create_spec(), allowed_hosts)


def test_download_rejects_non_path_destination(tmp_path):
    with pytest.raises(TypeError, match="Path"):
        download_package(
            create_spec(),
            str(tmp_path),
            {"packages.example.com"},
        )


@pytest.mark.parametrize(
    "response_url",
    [
        "http://packages.example.com/example.bin",
        "https://packages.example.com:8443/example.bin",
        "https://user:password@packages.example.com/example.bin",
        "https://evil.example.com/example.bin",
        "https://packages.example.com/example.bin#fragment",
    ],
)
def test_download_rejects_unsafe_final_response_url(
    tmp_path,
    monkeypatch,
    response_url,
):
    allow_storage(tmp_path, monkeypatch)

    content = b"test package"

    class Response:
        headers = {"Content-Length": str(len(content))}

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def geturl(self):
            return response_url

        def read(self, size):
            nonlocal content
            result = content[:size]
            content = content[size:]
            return result

    class Opener:
        def open(self, request, timeout):
            return Response()

    with pytest.raises(ValueError):
        download_package(
            create_spec(),
            tmp_path,
            {"packages.example.com"},
            opener=Opener(),
            safety_reserve_bytes=0,
        )

    assert list(tmp_path.glob(".starfleet-download-*.tmp")) == []
    assert not (tmp_path / "example.bin").exists()


def test_download_removes_promoted_file_if_final_verification_fails(
    tmp_path,
    monkeypatch,
):
    allow_storage(tmp_path, monkeypatch)

    original_verify = downloads.verify_package
    verification_calls = 0

    def fail_final_verification(artifact):
        nonlocal verification_calls
        verification_calls += 1

        if verification_calls == 2:
            raise ValueError("Simulated final verification failure.")

        return original_verify(artifact)

    monkeypatch.setattr(
        downloads,
        "verify_package",
        fail_final_verification,
    )

    content = b"test package"

    class Response:
        headers = {"Content-Length": str(len(content))}

        def __init__(self):
            self.remaining = content

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def geturl(self):
            return "https://packages.example.com/example.bin"

        def read(self, size):
            result = self.remaining[:size]
            self.remaining = self.remaining[size:]
            return result

    class Opener:
        def open(self, request, timeout):
            return Response()

    spec = create_spec(content)

    with pytest.raises(ValueError, match="final verification"):
        downloads.download_package(
            spec=spec,
            destination=tmp_path / "packages",
            allowed_hosts={"packages.example.com"},
            safety_reserve_bytes=0,
            opener=Opener(),
        )

    assert not (tmp_path / "packages" / "example.bin").exists()
    assert not list((tmp_path / "packages").glob(".starfleet-download-*.tmp"))

class FakeResponse:
    """Small response object for download tests."""

    def __init__(
        self,
        content: bytes,
        url: str = "https://packages.example.com/example.bin",
        headers: dict | None = None,
    ) -> None:
        self.stream = io.BytesIO(content)
        self.url = url
        self.headers = headers or {
            "Content-Length": str(len(content)),
        }

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.stream.close()

    def read(self, size: int = -1) -> bytes:
        return self.stream.read(size)

    def geturl(self) -> str:
        return self.url


class FakeOpener:
    """Return a configured response without using the network."""

    def __init__(self, response=None, error=None) -> None:
        self.response = response
        self.error = error
        self.called = False

    def open(self, request, timeout: float):
        self.called = True

        if self.error:
            raise self.error

        return self.response


def create_spec(
    content: bytes = b"example installation package",
    **overrides,
) -> DownloadSpec:
    """Create a valid package specification."""

    values = {
        "component_id": "example",
        "url": "https://packages.example.com/example.bin",
        "filename": "example.bin",
        "expected_sha256": hashlib.sha256(content).hexdigest(),
        "expected_size_bytes": len(content),
        "max_size_bytes": 1024,
    }

    values.update(overrides)

    return DownloadSpec(**values)


def allow_storage(tmp_path, monkeypatch):
    """Provide enough mocked storage for download safety checks."""

    total_bytes = 10 * 1024 * 1024 * 1024
    used_bytes = 1 * 1024 * 1024 * 1024
    free_bytes = total_bytes - used_bytes

    monkeypatch.setattr(
        "starfleet.environment.storage.assessment.shutil.disk_usage",
        lambda path: DiskUsage(
            total_bytes,
            used_bytes,
            free_bytes,
        ),
    )



def test_valid_package_downloads_and_verifies(
    tmp_path,
    monkeypatch,
) -> None:
    content = b"example installation package"
    allow_storage(tmp_path, monkeypatch)

    opener = FakeOpener(FakeResponse(content))

    result = download_package(
        spec=create_spec(content),
        destination=tmp_path / "packages",
        allowed_hosts={"packages.example.com"},
        opener=opener,
    )

    assert opener.called
    assert result.record.status == "downloaded"
    assert result.record.component_id == "example"
    assert result.record.size_bytes == len(content)
    assert result.verified_package.sha256 == hashlib.sha256(content).hexdigest()
    assert result.artifact.path.read_bytes() == content


def test_http_source_is_rejected(tmp_path) -> None:
    spec = create_spec(url="http://packages.example.com/example.bin")

    with pytest.raises(ValueError, match="HTTPS"):
        validate_download_spec(spec, {"packages.example.com"})


def test_unapproved_host_is_rejected(tmp_path) -> None:
    spec = create_spec()

    with pytest.raises(ValueError, match="not approved"):
        validate_download_spec(spec, {"other.example.com"})


def test_nonstandard_port_is_rejected() -> None:
    spec = create_spec(
        url="https://packages.example.com:8443/example.bin",
    )

    with pytest.raises(ValueError, match="port"):
        validate_download_spec(spec, {"packages.example.com"})


def test_embedded_credentials_are_rejected() -> None:
    spec = create_spec(
        url="https://user:password@packages.example.com/example.bin",
    )

    with pytest.raises(ValueError, match="credentials"):
        validate_download_spec(spec, {"packages.example.com"})


def test_path_traversal_filename_is_rejected() -> None:
    spec = create_spec(filename="../example.bin")

    with pytest.raises(ValueError, match="directory path"):
        validate_download_spec(spec, {"packages.example.com"})


def test_invalid_checksum_is_rejected() -> None:
    spec = create_spec(expected_sha256="invalid")

    with pytest.raises(ValueError, match="SHA-256"):
        validate_download_spec(spec, {"packages.example.com"})


def test_package_larger_than_limit_is_rejected(
    tmp_path,
    monkeypatch,
) -> None:
    content = b"x" * 20
    allow_storage(tmp_path, monkeypatch)

    spec = create_spec(
        content,
        expected_size_bytes=None,
        max_size_bytes=10,
    )

    opener = FakeOpener(FakeResponse(content))

    with pytest.raises(ValueError, match="size limit"):
        download_package(
            spec,
            tmp_path / "packages",
            {"packages.example.com"},
            opener=opener,
        )

    assert list((tmp_path / "packages").glob("*.bin")) == []


def test_checksum_mismatch_discards_temporary_file(
    tmp_path,
    monkeypatch,
) -> None:
    content = b"unexpected content"
    allow_storage(tmp_path, monkeypatch)

    spec = create_spec(
        content,
        expected_sha256="0" * 64,
    )

    opener = FakeOpener(FakeResponse(content))

    with pytest.raises(ValueError, match="checksum"):
        download_package(
            spec,
            tmp_path / "packages",
            {"packages.example.com"},
            opener=opener,
        )

    assert not list((tmp_path / "packages").glob(".starfleet-download-*.tmp"))


def test_wrong_content_length_is_rejected(
    tmp_path,
    monkeypatch,
) -> None:
    content = b"example package"
    allow_storage(tmp_path, monkeypatch)

    response = FakeResponse(
        content,
        headers={"Content-Length": "999"},
    )

    with pytest.raises(ValueError, match="content length"):
        download_package(
            create_spec(content),
            tmp_path / "packages",
            {"packages.example.com"},
            opener=FakeOpener(response),
        )


def test_redirect_to_unapproved_host_is_rejected(
    tmp_path,
    monkeypatch,
) -> None:
    content = b"example package"
    allow_storage(tmp_path, monkeypatch)

    response = FakeResponse(
        content,
        url="https://unapproved.example.org/example.bin",
    )

    with pytest.raises(ValueError, match="unexpected source"):
        download_package(
            create_spec(content),
            tmp_path / "packages",
            {"packages.example.com"},
            opener=FakeOpener(response),
        )


def test_existing_package_is_not_overwritten(
    tmp_path,
    monkeypatch,
) -> None:
    allow_storage(tmp_path, monkeypatch)

    destination = tmp_path / "packages"
    destination.mkdir()
    existing = destination / "example.bin"
    existing.write_bytes(b"existing file")

    opener = FakeOpener(FakeResponse(b"new package"))

    with pytest.raises(FileExistsError):
        download_package(
            create_spec(b"new package"),
            destination,
            {"packages.example.com"},
            opener=opener,
        )

    assert existing.read_bytes() == b"existing file"
    assert opener.called is False


def test_insufficient_storage_prevents_download(
    tmp_path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "starfleet.environment.storage.assessment.shutil.disk_usage",
        lambda path: DiskUsage(100_000, 99_999, 1),
    )

    destination = tmp_path / "packages"
    opener = FakeOpener(FakeResponse(b"package"))

    with pytest.raises(OSError, match="Insufficient storage"):
        download_package(
            create_spec(),
            destination,
            {"packages.example.com"},
            opener=opener,
        )

    assert opener.called is False
    assert not destination.exists()


def test_download_failure_leaves_no_temporary_file(
    tmp_path,
    monkeypatch,
) -> None:
    import urllib.error

    allow_storage(tmp_path, monkeypatch)

    opener = FakeOpener(
        error=urllib.error.URLError("connection failed"),
    )

    with pytest.raises(urllib.error.URLError):
        download_package(
            create_spec(),
            tmp_path / "packages",
            {"packages.example.com"},
            opener=opener,
        )

    assert not list((tmp_path / "packages").glob(".starfleet-download-*.tmp"))


def test_download_timeout_must_be_positive(tmp_path) -> None:
    with pytest.raises(ValueError, match="timeout"):
        download_package(
            create_spec(),
            tmp_path,
            {"packages.example.com"},
            timeout=0,
        )


def test_download_chunk_size_must_be_positive(tmp_path) -> None:
    with pytest.raises(ValueError, match="chunk size"):
        download_package(
            create_spec(),
            tmp_path,
            {"packages.example.com"},
            chunk_size=0,
        )
