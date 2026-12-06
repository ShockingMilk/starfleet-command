"""Tests for vendor-specific Windows installer providers."""

import hashlib
import subprocess
import sys
import types
from types import SimpleNamespace

import pytest

from starfleet.environment.installation.artifacts import VerifiedPackage
from starfleet.environment.installation.vendor_providers import (
    _latest_version,
    create_docker_desktop_provider,
    create_postgresql_windows_provider,
    detect_docker_desktop_version,
)


def create_package(tmp_path, component_id):
    """Create a real test package with matching integrity metadata."""

    package_path = tmp_path / "installer.exe"
    package_content = b"test installer"
    package_path.write_bytes(package_content)

    return VerifiedPackage(
        component_id=component_id,
        path=package_path.resolve(),
        sha256=hashlib.sha256(package_content).hexdigest(),
        size_bytes=len(package_content),
    )


def create_item(component_id: str, minimum_version: str):
    """Create a minimal installation plan item."""

    return SimpleNamespace(
        component_id=component_id,
        status="install_required",
        minimum_version=minimum_version,
    )


def create_docker_provider(
    tmp_path,
    runner,
    *,
    version: str = "4.100.1",
    identity: str = "test-docker-registry-verifier-v1",
):
    """Create a Docker provider with an isolated test installation path."""

    return create_docker_desktop_provider(
        tmp_path / "Programs" / "DockerDesktop",
        runner=runner,
        platform_name="nt",
        version_verifier=lambda: version,
        version_verifier_identity=identity,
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

    provider = create_docker_provider(tmp_path, runner)

    outcome = provider.install(
        create_item("docker_desktop", "4.100.1"),
        create_package(tmp_path, "docker_desktop"),
        tmp_path,
    )

    assert outcome.status == "installed"
    assert outcome.version == "4.100.1"
    assert commands[0][0][1:] == [
        "install",
        "--user",
        "--quiet",
    ]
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

    provider = create_docker_provider(
        tmp_path,
        runner,
        version="4.99.0",
    )

    with pytest.raises(RuntimeError, match="does not satisfy"):
        provider.install(
            create_item("docker_desktop", "4.100.1"),
            create_package(tmp_path, "docker_desktop"),
            tmp_path,
        )


def test_docker_version_selection_uses_numeric_comparison() -> None:
    assert _latest_version(
        ["4.99.0", "4.100.1", "4.20.0"]
    ) == "4.100.1"


def test_docker_version_selection_handles_trailing_zeroes() -> None:
    assert _latest_version(
        ["4.20", "4.20.0"]
    ) in {"4.20", "4.20.0"}


def test_docker_provider_requires_identity_for_custom_verifier(
    tmp_path,
) -> None:
    with pytest.raises(
        ValueError,
        match="version_verifier_identity",
    ):
        create_docker_desktop_provider(
            tmp_path / "Programs" / "DockerDesktop",
            runner=subprocess.run,
            platform_name="nt",
            version_verifier=lambda: "4.100.1",
        )


def test_docker_provider_identity_changes_with_verifier_identity(
    tmp_path,
) -> None:
    first = create_docker_provider(
        tmp_path,
        subprocess.run,
        identity="registry-strategy-one",
    )

    second = create_docker_provider(
        tmp_path,
        subprocess.run,
        identity="registry-strategy-two",
    )

    assert first.approval_identity() != second.approval_identity()


def test_docker_provider_rejects_custom_installation_directory(
    tmp_path,
) -> None:
    with pytest.raises(ValueError, match="vendor-defined"):
        create_docker_desktop_provider(
            tmp_path / "CustomDockerLocation",
            runner=subprocess.run,
            platform_name="nt",
            version_verifier=lambda: "4.100.1",
            version_verifier_identity="custom-test",
        )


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

    assert "--mode" in installer_arguments
    assert installer_arguments[
        installer_arguments.index("--mode") + 1
    ] == "qt"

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

    with pytest.raises(ValueError, match="does not match"):
        provider.install(
            create_item("different", "18.7"),
            create_package(tmp_path, "postgresql"),
            tmp_path,
        )


def test_postgresql_provider_rejects_overlapping_directories(
    tmp_path,
) -> None:
    install_location = tmp_path / "postgresql"
    data_directory = install_location / "data"

    with pytest.raises(ValueError, match="must be separate"):
        create_postgresql_windows_provider(
            install_location,
            data_directory,
            runner=subprocess.run,
            platform_name="nt",
        )


def test_postgresql_provider_rejects_data_directory_containing_programs(
    tmp_path,
) -> None:
    data_directory = tmp_path / "postgresql"
    install_location = data_directory / "programs"

    with pytest.raises(ValueError, match="must be separate"):
        create_postgresql_windows_provider(
            install_location,
            data_directory,
            runner=subprocess.run,
            platform_name="nt",
        )


class FakeRegistryKey:
    """In-memory Windows Registry key used by tests."""

    def __init__(self, records=None):
        self.records = records or {}

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False


class FakeRegistryEntry:
    """In-memory Registry application entry."""

    def __init__(self, values):
        self.values = values

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False


def install_fake_winreg(monkeypatch, records_by_view):
    """Install a fake winreg module for isolated registry tests."""

    fake_winreg = types.ModuleType("winreg")

    fake_winreg.HKEY_CURRENT_USER = object()
    fake_winreg.HKEY_LOCAL_MACHINE = object()

    fake_winreg.KEY_READ = 0x20019
    fake_winreg.KEY_WOW64_64KEY = 0x0100
    fake_winreg.KEY_WOW64_32KEY = 0x0200

    uninstall_key = (
        r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    )

    root_calls = []

    def open_key(key, subkey, *args):
        if key is fake_winreg.HKEY_CURRENT_USER:
            root_calls.append((key, subkey, args))

            if subkey != uninstall_key:
                raise OSError("Unexpected Registry path.")

            access = args[-1]

            if access & fake_winreg.KEY_WOW64_64KEY:
                records = records_by_view.get("64", {})
            elif access & fake_winreg.KEY_WOW64_32KEY:
                records = records_by_view.get("32", {})
            else:
                raise OSError("Unexpected Registry view.")

            return FakeRegistryKey(records)

        if isinstance(key, FakeRegistryKey):
            if subkey not in key.records:
                raise OSError("Registry entry not found.")

            return FakeRegistryEntry(key.records[subkey])

        raise OSError("Unexpected Registry root.")

    def enum_key(key, index):
        names = list(key.records)

        if index >= len(names):
            raise OSError("No more Registry entries.")

        return names[index]

    def query_value_ex(key, value_name):
        if not isinstance(key, FakeRegistryEntry):
            raise OSError("Invalid Registry entry.")

        if value_name not in key.values:
            raise OSError("Registry value not found.")

        return key.values[value_name], None

    fake_winreg.OpenKey = open_key
    fake_winreg.EnumKey = enum_key
    fake_winreg.QueryValueEx = query_value_ex

    monkeypatch.setitem(sys.modules, "winreg", fake_winreg)

    return fake_winreg, root_calls


def test_docker_version_detection_uses_hkcu_and_numeric_order(
    monkeypatch,
):
    """Docker detection uses HKCU and selects the newest version."""

    records_by_view = {
        "64": {
            "Docker-Old": {
                "DisplayName": "Docker Desktop",
                "DisplayVersion": "4.99.0",
            },
            "Docker-New": {
                "DisplayName": "Docker Desktop",
                "DisplayVersion": "4.100.1",
            },
            "Other-App": {
                "DisplayName": "Another Application",
                "DisplayVersion": "99.0.0",
            },
            "Docker-Malformed": {
                "DisplayName": "Docker Desktop",
                "DisplayVersion": "4.200.0-preview",
            },
        },
        "32": {
            "Docker-32": {
                "DisplayName": "Docker Desktop",
                "DisplayVersion": "4.98.0",
            },
        },
    }

    fake_winreg, root_calls = install_fake_winreg(
        monkeypatch,
        records_by_view,
    )

    detected_version = detect_docker_desktop_version()

    assert detected_version == "4.100.1"

    # Both Registry views must be read under the current user.
    assert len(root_calls) == 2

    assert all(
        root is fake_winreg.HKEY_CURRENT_USER
        for root, _, _ in root_calls
    )

    # No all-users Registry root should be accessed.
    assert all(
        root is not fake_winreg.HKEY_LOCAL_MACHINE
        for root, _, _ in root_calls
    )


def test_docker_version_detection_fails_without_valid_hkcu_record(
    monkeypatch,
):
    """Detection must fail when no valid per-user Docker record exists."""

    records_by_view = {
        "64": {
            "Other-App": {
                "DisplayName": "Another Application",
                "DisplayVersion": "99.0.0",
            },
            "Docker-Malformed": {
                "DisplayName": "Docker Desktop",
                "DisplayVersion": "not-a-version",
            },
        },
        "32": {},
    }

    install_fake_winreg(monkeypatch, records_by_view)

    with pytest.raises(
        FileNotFoundError,
        match="Docker Desktop was not found",
    ):
        detect_docker_desktop_version()
