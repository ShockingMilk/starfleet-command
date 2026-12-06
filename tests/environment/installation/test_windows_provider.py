"""Tests for the Windows executable installer provider."""

import hashlib
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from starfleet.environment.installation.artifacts import VerifiedPackage
from starfleet.environment.installation.windows_provider import (
    WindowsInstallerConfiguration,
    WindowsInstallerProvider,
)


def create_provider(
    tmp_path: Path,
    runner,
    **overrides,
) -> WindowsInstallerProvider:
    """Create a configured Windows provider for testing."""

    verification_executable = tmp_path / "verify.exe"
    verification_executable.write_bytes(b"test executable")

    values = {
        "installer_arguments": ("--install",),
        "verification_executable": str(verification_executable),
        "verification_arguments": ("--version",),
        "version_pattern": r"Version:\s*(\d+\.\d+\.\d+)",
        "install_location": tmp_path / "installed",
        "timeout_seconds": 120,
    }

    values.update(overrides)

    configuration = WindowsInstallerConfiguration(**values)

    return WindowsInstallerProvider(
        configuration,
        runner=runner,
        platform_name="nt",
    )


def create_item(
    component_id: str = "example",
    minimum_version: str = "1.0.0",
):
    """Create a minimal installation plan item."""

    return SimpleNamespace(
        component_id=component_id,
        status="install_required",
        minimum_version=minimum_version,
    )


def create_package(
    tmp_path,
    component_id: str = "example",
) -> VerifiedPackage:
    """Create a test package with matching integrity metadata."""


    package_path = tmp_path / "installer.exe"
    package_content = b"test installer"
    package_path.write_bytes(package_content)

    return VerifiedPackage(
        component_id=component_id,
        path=package_path.resolve(),
        sha256=hashlib.sha256(package_content).hexdigest(),
        size_bytes=len(package_content),
    )


def successful_runner(commands):
    """Create a runner that succeeds for installation and verification."""

    def run(command, **kwargs):
        commands.append((command, kwargs))

        if command[0].endswith("installer.exe"):
            return subprocess.CompletedProcess(
                command,
                0,
                stdout="Installation complete",
                stderr="",
            )

        return subprocess.CompletedProcess(
            command,
            0,
            stdout="Version: 1.2.3",
            stderr="",
        )

    return run


def test_installer_runs_and_verifies_version(tmp_path) -> None:
    commands = []
    provider = create_provider(
        tmp_path,
        successful_runner(commands),
    )

    outcome = provider.install(
        create_item(),
        create_package(tmp_path),
        tmp_path,
    )

    assert outcome.status == "installed"
    assert outcome.version == "1.2.3"
    assert len(commands) == 2

    for _, arguments in commands:
        assert arguments["shell"] is False
        assert arguments["check"] is False


def test_installer_rejects_non_windows_platform(tmp_path) -> None:
    provider = create_provider(
        tmp_path,
        successful_runner([]),
    )
    provider.platform_name = "posix"

    with pytest.raises(OSError, match="only run on Windows"):
        provider.install(
            create_item(),
            create_package(tmp_path),
            tmp_path,
        )


def test_installer_rejects_wrong_component(tmp_path) -> None:
    provider = create_provider(
        tmp_path,
        successful_runner([]),
    )

    package = VerifiedPackage(
        component_id="different",
        path=create_package(tmp_path).path,
        sha256="a" * 64,
        size_bytes=14,
    )

    with pytest.raises(ValueError, match="does not match"):
        provider.install(
            create_item(),
            package,
            tmp_path,
        )


def test_installer_rejects_non_exe_package(tmp_path) -> None:
    provider = create_provider(
        tmp_path,
        successful_runner([]),
    )

    package_path = tmp_path / "installer.msi"
    package_path.write_bytes(b"test")

    package = VerifiedPackage(
        component_id="example",
        path=package_path,
        sha256="a" * 64,
        size_bytes=4,
    )

    with pytest.raises(ValueError, match=".exe"):
        provider.install(
            create_item(),
            package,
            tmp_path,
        )


def test_installer_failure_is_reported(tmp_path) -> None:
    def runner(command, **kwargs):
        return subprocess.CompletedProcess(
            command,
            1603,
            stdout="",
            stderr="Installation failed",
        )

    provider = create_provider(tmp_path, runner)

    with pytest.raises(RuntimeError, match="exit code 1603"):
        provider.install(
            create_item(),
            create_package(tmp_path),
            tmp_path,
        )


def test_version_verification_failure_is_reported(tmp_path) -> None:
    def runner(command, **kwargs):
        if command[0].endswith("installer.exe"):
            return subprocess.CompletedProcess(
                command,
                0,
                stdout="Complete",
                stderr="",
            )

        return subprocess.CompletedProcess(
            command,
            1,
            stdout="",
            stderr="Verification failed",
        )

    provider = create_provider(tmp_path, runner)

    with pytest.raises(RuntimeError, match="verification failed"):
        provider.install(
            create_item(),
            create_package(tmp_path),
            tmp_path,
        )


def test_unparseable_version_is_rejected(tmp_path) -> None:
    def runner(command, **kwargs):
        if command[0].endswith("installer.exe"):
            return subprocess.CompletedProcess(command, 0, "", "")

        return subprocess.CompletedProcess(
            command,
            0,
            stdout="Version unknown",
            stderr="",
        )

    provider = create_provider(tmp_path, runner)

    with pytest.raises(RuntimeError, match="could not be verified"):
        provider.install(
            create_item(),
            create_package(tmp_path),
            tmp_path,
        )


def test_version_below_minimum_is_rejected(tmp_path) -> None:
    commands = []

    def runner(command, **kwargs):
        commands.append(command)

        if command[0].endswith("installer.exe"):
            return subprocess.CompletedProcess(command, 0, "", "")

        return subprocess.CompletedProcess(
            command,
            0,
            stdout="Version: 1.0.0",
            stderr="",
        )

    provider = create_provider(tmp_path, runner)

    with pytest.raises(RuntimeError, match="does not satisfy"):
        provider.install(
            create_item(minimum_version="2.0.0"),
            create_package(tmp_path),
            tmp_path,
        )


def test_missing_verification_executable_is_rejected(tmp_path) -> None:
    provider = create_provider(
        tmp_path,
        successful_runner([]),
        verification_executable=str(tmp_path / "missing.exe"),
    )

    with pytest.raises(FileNotFoundError, match="not found"):
        provider.install(
            create_item(),
            create_package(tmp_path),
            tmp_path,
        )


def test_plan_item_must_require_installation(tmp_path) -> None:
    provider = create_provider(
        tmp_path,
        successful_runner([]),
    )

    item = create_item()
    item.status = "satisfied"

    with pytest.raises(ValueError, match="not marked for installation"):
        provider.install(
            item,
            create_package(tmp_path),
            tmp_path,
        )


def test_version_comparison_supports_multiple_parts(tmp_path) -> None:
    provider = create_provider(
        tmp_path,
        successful_runner([]),
    )

    assert provider._version_parts("18.7.2") > provider._version_parts("18.6")
    assert provider._version_parts("1.10") > provider._version_parts("1.9")
