"""Tests for installation package integrity verification."""

import hashlib

import pytest

from starfleet.environment.installation.artifacts import (
    PackageArtifact,
    verify_package,
)


def create_artifact(path) -> PackageArtifact:
    """Create an artifact matching a test package."""

    content = b"example installation package"
    path.write_bytes(content)

    return PackageArtifact(
        component_id="example",
        path=path,
        expected_sha256=hashlib.sha256(content).hexdigest(),
        expected_size_bytes=len(content),
    )


def test_valid_package_passes_verification(tmp_path) -> None:
    path = tmp_path / "example-installer.bin"
    artifact = create_artifact(path)

    verified = verify_package(artifact)

    assert verified.component_id == "example"
    assert verified.path == path.resolve()
    assert verified.size_bytes == path.stat().st_size


def test_missing_package_is_rejected(tmp_path) -> None:
    artifact = PackageArtifact(
        component_id="example",
        path=tmp_path / "missing.bin",
        expected_sha256="0" * 64,
    )

    with pytest.raises(FileNotFoundError):
        verify_package(artifact)


def test_package_with_wrong_checksum_is_rejected(tmp_path) -> None:
    path = tmp_path / "example.bin"
    path.write_bytes(b"unexpected contents")

    artifact = PackageArtifact(
        component_id="example",
        path=path,
        expected_sha256="0" * 64,
    )

    with pytest.raises(ValueError, match="checksum"):
        verify_package(artifact)


def test_package_with_wrong_size_is_rejected(tmp_path) -> None:
    path = tmp_path / "example.bin"
    artifact = create_artifact(path)

    incorrect_artifact = PackageArtifact(
        component_id=artifact.component_id,
        path=artifact.path,
        expected_sha256=artifact.expected_sha256,
        expected_size_bytes=1,
    )

    with pytest.raises(ValueError, match="size"):
        verify_package(incorrect_artifact)


def test_invalid_checksum_format_is_rejected(tmp_path) -> None:
    path = tmp_path / "example.bin"
    path.write_bytes(b"example")

    artifact = PackageArtifact(
        component_id="example",
        path=path,
        expected_sha256="not-a-valid-checksum",
    )

    with pytest.raises(ValueError, match="SHA-256"):
        verify_package(artifact)


def test_directory_cannot_be_used_as_package(tmp_path) -> None:
    artifact = PackageArtifact(
        component_id="example",
        path=tmp_path,
        expected_sha256="0" * 64,
    )

    with pytest.raises(ValueError, match="not a file"):
        verify_package(artifact)
