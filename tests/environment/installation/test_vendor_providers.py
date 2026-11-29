"""Tests for vendor-specific Windows installer providers."""

import subprocess
from pathlib import Path
from types import SimpleNamespace

from starfleet.environment.installation.artifacts import VerifiedPackage
from starfleet.environment.installation.vendor_providers import (
    create_docker_desktop_provider,
    create_postgresql_windows_provider,
)


def create_package(tmp_path: Path, component_id: str) -> VerifiedPackage:
    """Create a test package."""

    installer = tmp_path / "installer.exe"
    installer.write_bytes(b"test installer")

    return VerifiedPackage(
        component_id=component_id,
        path=installer,
        sha256="a" * 64,
        size_bytes=14,
    )


def create_item(component_id: str, minimum_version: str):
    """Create a minimal installation plan item."""

    return SimpleNamespace(
        component_id=component_id,
        status="install_required",
        minimum_version=minimum_version,
    )


def test_docker_provider_uses_per_user_installation(
    tmp_path,
) -> None:
    commands = []

    def runner(command, **kwargs):
        commands.append((command, kwargs))

        return subprocess.CompletedProcess(
            command,
            0,
            stdout="Installation complete",
            stderr="",
        )

    provider = create_docker_desktop_provider(
        tmp_path / "DockerDesktop",
        runner=runner,
        platform_name="nt",
        version_verifier=lambda: "4.100.1",
    )

    outcome = provider.install(
        create_item("docker_desktop", "4.100.1"),
        create_package(tmp_path, "docker_desktop"),
        tmp_path,
    )

    assert outcome.status == "installed"
    assert outcome.version == "4.100.1"
    assert commands[0][0][1:] == ["install", "--user"]
    assert commands[0][1]["shell"] is False


def test_docker_provider_rejects_insufficient_version(
    tmp_path,
) -> None:
    def runner(command, **kwargs):
        return subprocess.CompletedProcess(
            command,
            0,
            stdout="Installation complete",
            stderr="",
        )

    provider = create_docker_desktop_provider(
        tmp_path / "DockerDesktop",
        runner=runner,
        platform_name="nt",
        version_verifier=lambda: "4.99.0",
    )

    try:
        provider.install(
            create_item("docker_desktop", "4.100.1"),
            create_package(tmp_path, "docker_desktop"),
            tmp_path,
        )
    except RuntimeError as error:
        assert "does not satisfy" in str(error)
    else:
        raise AssertionError("An insufficient Docker version was accepted.")


def test_postgresql_provider_uses_separate_program_and_data_paths(
    tmp_path,
) -> None:
    install_location = tmp_path / "postgresql" / "18"
    data_directory = tmp_path / "database-data"

    verification_executable = install_location / "bin" / "pg_config.exe"
    verification_executable.parent.mkdir(parents=True)
    verification_executable.write_bytes(b"test executable")

    commands = []

    def runner(command, **kwargs):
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
            stdout="PostgreSQL 18.7",
            stderr="",
        )

    provider = create_postgresql_windows_provider(
        install_location,
        data_directory,
        runner=runner,
        platform_name="nt",
    )

    outcome = provider.install(
        create_item("postgresql", "18.7"),
        create_package(tmp_path, "postgresql"),
        tmp_path,
    )

    assert outcome.status == "installed"
    assert outcome.version == "18.7"
    assert outcome.install_location == str(install_location)

    installer_arguments = commands[0][0]

    assert "--prefix" in installer_arguments
    assert str(install_location) in installer_arguments
    assert "--datadir" in installer_arguments
    assert str(data_directory) in installer_arguments

    verification_arguments = commands[1][0]

    assert verification_arguments[0] == str(verification_executable)
    assert verification_arguments[1] == "--version"


def test_postgresql_provider_rejects_wrong_component(
    tmp_path,
) -> None:
    install_location = tmp_path / "postgresql" / "18"
    data_directory = tmp_path / "database-data"

    provider = create_postgresql_windows_provider(
        install_location,
        data_directory,
        runner=subprocess.run,
        platform_name="nt",
    )

    try:
        provider.install(
            create_item("different", "18.7"),
            create_package(tmp_path, "postgresql"),
            tmp_path,
        )
    except ValueError as error:
        assert "does not match" in str(error)
    else:
        raise AssertionError("A mismatched package was accepted.")
