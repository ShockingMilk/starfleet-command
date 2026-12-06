"""Regression tests for installation provider contracts and safety."""

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from starfleet.environment.installation.artifacts import (
    PackageArtifact,
    VerifiedPackage,
    verify_existing_package,
    verify_package,
)
from starfleet.environment.installation.versioning import (
    compare_versions,
    version_parts,
    version_satisfies_minimum,
)
from starfleet.environment.installation.windows_provider import (
    WindowsInstallerConfiguration,
    WindowsInstallerProvider,
)


def _configuration(
    install_location: Path,
    *,
    mode: str = "unattended",
) -> WindowsInstallerConfiguration:
    return WindowsInstallerConfiguration(
        installer_arguments=("/quiet",),
        verification_executable="",
        verification_arguments=(),
        version_pattern=r"(\d+\.\d+\.\d+)",
        install_location=install_location,
        installer_mode=mode,
    )


def _verified_package(path: Path) -> VerifiedPackage:
    content = path.read_bytes()

    return VerifiedPackage(
        component_id="sample",
        path=path.resolve(),
        sha256=hashlib.sha256(content).hexdigest(),
        size_bytes=len(content),
    )


def _plan_item(status: str = "install_required") -> SimpleNamespace:
    return SimpleNamespace(
        component_id="sample",
        minimum_version="3.15.0",
        status=status,
    )


def test_version_parser_rejects_partial_or_decorated_versions() -> None:
    for value in (
        "",
        "v3.15.2",
        "3.15.2junk",
        "3.15.2rc1",
        "3..15",
        "3.15.",
        "3.15.2+build",
    ):
        with pytest.raises(ValueError):
            version_parts(value)


def test_version_comparison_treats_trailing_zeroes_as_equal() -> None:
    assert compare_versions("18.7", "18.7.0") == 0
    assert compare_versions("18.7.1", "18.7") == 1
    assert compare_versions("1.10", "1.9") == 1
    assert version_satisfies_minimum("18.7.0", "18.7")


def test_provider_identity_changes_when_configuration_changes(
    tmp_path: Path,
) -> None:
    first = WindowsInstallerProvider(
        _configuration(tmp_path / "first"),
        platform_name="nt",
        version_verifier=lambda: "3.15.0",
    )

    second = WindowsInstallerProvider(
        _configuration(tmp_path / "second"),
        platform_name="nt",
        version_verifier=lambda: "3.15.0",
    )

    assert first.approval_identity() != second.approval_identity()


def test_provider_identity_changes_when_installer_mode_changes(
    tmp_path: Path,
) -> None:
    unattended = WindowsInstallerProvider(
        _configuration(
            tmp_path / "install",
            mode="unattended",
        ),
        platform_name="nt",
        version_verifier=lambda: "3.15.0",
    )

    interactive = WindowsInstallerProvider(
        _configuration(
            tmp_path / "install",
            mode="interactive",
        ),
        platform_name="nt",
        version_verifier=lambda: "3.15.0",
    )

    assert unattended.approval_identity() != interactive.approval_identity()


def test_provider_rejects_invalid_timeout(
    tmp_path: Path,
) -> None:
    configuration = WindowsInstallerConfiguration(
        installer_arguments=("/quiet",),
        verification_executable="",
        verification_arguments=(),
        version_pattern=r"(\d+\.\d+)",
        install_location=tmp_path,
        timeout_seconds=True,
    )

    with pytest.raises(ValueError):
        WindowsInstallerProvider(
            configuration,
            platform_name="nt",
            version_verifier=lambda: "3.15.0",
        )


def test_provider_rejects_invalid_installer_mode(
    tmp_path: Path,
) -> None:
    configuration = WindowsInstallerConfiguration(
        installer_arguments=("/quiet",),
        verification_executable="",
        verification_arguments=(),
        version_pattern=r"(\d+\.\d+)",
        install_location=tmp_path,
        installer_mode="sometimes",
    )

    with pytest.raises(ValueError):
        WindowsInstallerProvider(
            configuration,
            platform_name="nt",
            version_verifier=lambda: "3.15.0",
        )


def test_interactive_installer_does_not_capture_output(
    tmp_path: Path,
) -> None:
    package_path = tmp_path / "installer.exe"
    package_path.write_bytes(b"test installer")
    package = _verified_package(package_path)
    calls: list[dict] = []

    def runner(command: list[str], **kwargs: object) -> SimpleNamespace:
        calls.append(kwargs)
        return SimpleNamespace(
            returncode=0,
            stdout="",
            stderr="",
        )

    provider = WindowsInstallerProvider(
        _configuration(
            tmp_path / "installed",
            mode="interactive",
        ),
        runner=runner,
        platform_name="nt",
        version_verifier=lambda: "3.15.1",
    )

    outcome = provider.install(
        _plan_item(),
        package,
        tmp_path,
    )

    assert outcome.status == "installed"
    assert calls
    assert "capture_output" not in calls[0]
    assert "text" not in calls[0]


def test_unattended_installer_captures_output(
    tmp_path: Path,
) -> None:
    package_path = tmp_path / "installer.exe"
    package_path.write_bytes(b"test installer")
    package = _verified_package(package_path)
    calls: list[dict] = []

    def runner(command: list[str], **kwargs: object) -> SimpleNamespace:
        calls.append(kwargs)
        return SimpleNamespace(
            returncode=0,
            stdout="",
            stderr="",
        )

    provider = WindowsInstallerProvider(
        _configuration(tmp_path / "installed"),
        runner=runner,
        platform_name="nt",
        version_verifier=lambda: "3.15.1",
    )

    outcome = provider.install(
        _plan_item(),
        package,
        tmp_path,
    )

    assert outcome.status == "installed"
    assert calls[0]["capture_output"] is True
    assert calls[0]["text"] is True


def test_authorized_upgrade_status_can_reach_provider(
    tmp_path: Path,
) -> None:
    package_path = tmp_path / "installer.exe"
    package_path.write_bytes(b"test installer")
    package = _verified_package(package_path)
    calls: list[list[str]] = []

    def runner(command: list[str], **kwargs: object) -> SimpleNamespace:
        calls.append(command)
        return SimpleNamespace(
            returncode=0,
            stdout="",
            stderr="",
        )

    provider = WindowsInstallerProvider(
        _configuration(tmp_path / "installed"),
        runner=runner,
        platform_name="nt",
        version_verifier=lambda: "3.16.0",
    )

    outcome = provider.install(
        _plan_item("version_incompatible"),
        package,
        tmp_path,
    )

    assert outcome.status == "installed"
    assert calls


def test_provider_rejects_malformed_verified_version(
    tmp_path: Path,
) -> None:
    package_path = tmp_path / "installer.exe"
    package_path.write_bytes(b"test installer")
    package = _verified_package(package_path)

    provider = WindowsInstallerProvider(
        _configuration(tmp_path / "installed"),
        runner=lambda command, **kwargs: SimpleNamespace(
            returncode=0,
            stdout="",
            stderr="",
        ),
        platform_name="nt",
        version_verifier=lambda: "3.15.0junk",
    )

    with pytest.raises(ValueError):
        provider.install(
            _plan_item(),
            package,
            tmp_path,
        )


def test_provider_rejects_package_changed_after_verification(
    tmp_path: Path,
) -> None:
    package_path = tmp_path / "installer.exe"
    package_path.write_bytes(b"original installer")
    package = _verified_package(package_path)

    package_path.write_bytes(b"modified installer")

    provider = WindowsInstallerProvider(
        _configuration(tmp_path / "installed"),
        runner=lambda command, **kwargs: SimpleNamespace(
            returncode=0,
            stdout="",
            stderr="",
        ),
        platform_name="nt",
        version_verifier=lambda: "3.15.1",
    )

    with pytest.raises(ValueError):
        provider.install(
            _plan_item(),
            package,
            tmp_path,
        )


def test_artifact_verification_rejects_symbolic_link(
    tmp_path: Path,
) -> None:
    target = tmp_path / "real-installer.exe"
    target.write_bytes(b"installer")

    link = tmp_path / "linked-installer.exe"

    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip(
            "Symbolic links are unavailable in this test environment."
        )

    artifact = PackageArtifact(
        component_id="sample",
        path=link,
        expected_sha256=hashlib.sha256(b"installer").hexdigest(),
        expected_size_bytes=len(b"installer"),
    )

    with pytest.raises(ValueError):
        verify_package(artifact)


def test_verified_package_recheck_accepts_unchanged_file(
    tmp_path: Path,
) -> None:
    package_path = tmp_path / "installer.exe"
    package_path.write_bytes(b"installer")

    verified = _verified_package(package_path)

    verify_existing_package(verified)


def test_verified_package_recheck_rejects_changed_file(
    tmp_path: Path,
) -> None:
    package_path = tmp_path / "installer.exe"
    package_path.write_bytes(b"installer")

    verified = _verified_package(package_path)
    package_path.write_bytes(b"changed")

    with pytest.raises(ValueError):
        verify_existing_package(verified)
