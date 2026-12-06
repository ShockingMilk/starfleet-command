"""Tests for installation package integrity verification."""

import hashlib
import os

import pytest

import starfleet.environment.installation.artifacts as artifacts
from starfleet.environment.installation.artifacts import (
    PackageArtifact,
    VerifiedPackage,
    verify_existing_package,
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

def test_invalid_artifact_object_is_rejected() -> None:
    with pytest.raises(TypeError, match="PackageArtifact"):
        verify_package(None)


@pytest.mark.parametrize(
    "component_id",
    ["", "   ", None, 123],
)
def test_invalid_component_id_is_rejected(tmp_path, component_id) -> None:
    path = tmp_path / "example.bin"
    path.write_bytes(b"example")

    artifact = PackageArtifact(
        component_id=component_id,
        path=path,
        expected_sha256=hashlib.sha256(b"example").hexdigest(),
    )

    with pytest.raises(ValueError, match="component_id"):
        verify_package(artifact)


@pytest.mark.parametrize("size", [True, -1, 1.5, "10"])
def test_invalid_expected_size_is_rejected(tmp_path, size) -> None:
    path = tmp_path / "example.bin"
    path.write_bytes(b"example")

    artifact = PackageArtifact(
        component_id="example",
        path=path,
        expected_sha256=hashlib.sha256(b"example").hexdigest(),
        expected_size_bytes=size,
    )

    with pytest.raises(ValueError, match="non-negative integer"):
        verify_package(artifact)


def test_symbolic_link_package_is_rejected(tmp_path) -> None:
    target = tmp_path / "target.bin"
    target.write_bytes(b"example")

    link = tmp_path / "linked.bin"

    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symbolic links are unavailable in this environment.")

    artifact = PackageArtifact(
        component_id="example",
        path=link,
        expected_sha256=hashlib.sha256(b"example").hexdigest(),
    )

    with pytest.raises(ValueError, match="symbolic link"):
        verify_package(artifact)


def test_package_replacement_during_hashing_is_detected(
    tmp_path,
    monkeypatch,
) -> None:
    path = tmp_path / "example.bin"
    replacement = tmp_path / "replacement.bin"

    original_content = b"example installation package"
    replacement_content = b"replacement package contents"

    path.write_bytes(original_content)
    replacement.write_bytes(replacement_content)

    artifact = PackageArtifact(
        component_id="example",
        path=path,
        expected_sha256=hashlib.sha256(original_content).hexdigest(),
    )

    original_open = os.open
    replaced = False

    def replace_before_open(file_path, flags, *args, **kwargs):
        nonlocal replaced

        if not replaced:
            replaced = True
            os.replace(replacement, path)

        return original_open(file_path, flags, *args, **kwargs)

    monkeypatch.setattr(artifacts.os, "open", replace_before_open)

    with pytest.raises(ValueError, match="changed while it was being opened"):
        verify_package(artifact)


def test_existing_package_rejects_invalid_metadata(tmp_path) -> None:
    package = VerifiedPackage(
        component_id="example",
        path=tmp_path / "example.bin",
        sha256="not-a-valid-hash",
        size_bytes=10,
    )

    with pytest.raises(ValueError, match="SHA-256"):
        verify_existing_package(package)


def test_existing_package_rejects_boolean_size(tmp_path) -> None:
    package = VerifiedPackage(
        component_id="example",
        path=tmp_path / "example.bin",
        sha256="a" * 64,
        size_bytes=True,
    )

    with pytest.raises(ValueError, match="non-negative integer"):
        verify_existing_package(package)
