"""Vendor-specific Windows installer configurations."""

import os
import re
from collections.abc import Callable
from functools import cmp_to_key
from pathlib import Path

from starfleet.environment.installation.versioning import (
    compare_versions,
    version_parts,
)
from starfleet.environment.installation.windows_provider import (
    WindowsInstallerConfiguration,
    WindowsInstallerProvider,
)


def _latest_version(versions: list[str]) -> str:
    """Select the newest version using numeric version comparison."""

    if not versions:
        raise ValueError("At least one version is required.")

    return max(
        versions,
        key=cmp_to_key(compare_versions),
    )


def detect_docker_desktop_version() -> str:
    """Read the current user's Docker Desktop version from HKCU."""

    import winreg

    uninstall_key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"

    registry_views = (
        winreg.KEY_WOW64_64KEY,
        winreg.KEY_WOW64_32KEY,
    )

    versions: list[str] = []

    # Docker's per-user installation registers under HKCU.
    # HKLM records belong to all-users installations and must not be
    # mistaken for the installation this provider is managing.
    for view in registry_views:
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                uninstall_key,
                0,
                winreg.KEY_READ | view,
            ) as parent_key:
                index = 0

                while True:
                    try:
                        subkey_name = winreg.EnumKey(
                            parent_key,
                            index,
                        )
                    except OSError:
                        break

                    index += 1

                    try:
                        with winreg.OpenKey(
                            parent_key,
                            subkey_name,
                        ) as application_key:
                            display_name = winreg.QueryValueEx(
                                application_key,
                                "DisplayName",
                            )[0]

                            if (
                                not isinstance(display_name, str)
                                or display_name.strip().casefold()
                                != "docker desktop"
                            ):
                                continue

                            display_version = winreg.QueryValueEx(
                                application_key,
                                "DisplayVersion",
                            )[0]

                            if not isinstance(display_version, str):
                                continue

                            version = display_version.strip()

                            if re.fullmatch(
                                r"\d+(?:\.\d+)+",
                                version,
                            ):
                                version_parts(version)
                                versions.append(version)

                    except OSError:
                        continue

        except OSError:
            continue

    if not versions:
        raise FileNotFoundError(
            "Docker Desktop was not found in the current user's "
            "Windows uninstall records."
        )

    return _latest_version(versions)


def _validate_docker_install_location(
    install_location: Path,
) -> Path:
    """Validate Docker's vendor-defined per-user installation path."""

    if not isinstance(install_location, Path):
        raise TypeError(
            "Docker installation location must be a pathlib.Path."
        )

    location = install_location.expanduser().resolve()

    parts = tuple(
        part.casefold()
        for part in location.parts
    )

    if len(parts) < 2 or parts[-2:] != (
        "programs",
        "dockerdesktop",
    ):
        raise ValueError(
            "Docker per-user installation must use the vendor-defined "
            "Programs/DockerDesktop directory under LOCALAPPDATA."
        )

    return location


def create_docker_desktop_provider(
    install_location: Path,
    *,
    runner: Callable,
    platform_name: str | None = None,
    version_verifier: Callable[[], str] | None = None,
    version_verifier_identity: str | None = None,
) -> WindowsInstallerProvider:
    """Create an unattended per-user Docker Desktop installer provider.

    Docker installs per-user to:
        %LOCALAPPDATA%\\Programs\\DockerDesktop

    The supplied location is recorded as the expected installation location.
    It cannot be used to select an arbitrary installation directory.
    """

    install_location = _validate_docker_install_location(
        install_location
    )

    if version_verifier is None:
        version_verifier = detect_docker_desktop_version
        verifier_identity = (
            "docker-desktop-windows-hkcu-uninstall-registry"
        )
    else:
        if (
            not isinstance(version_verifier_identity, str)
            or not version_verifier_identity.strip()
        ):
            raise ValueError(
                "A stable version_verifier_identity is required "
                "when supplying a custom Docker version verifier."
            )

        verifier_identity = (
            "docker-desktop-custom-verifier:"
            f"{version_verifier_identity.strip()}"
        )

    configuration = WindowsInstallerConfiguration(
        installer_arguments=(
            "install",
            "--user",
            "--quiet",
        ),
        verification_executable="",
        verification_arguments=(),
        version_pattern=r"(\d+(?:\.\d+)+)",
        install_location=install_location,
        timeout_seconds=3600,
        installer_mode="unattended",
        verification_identity=verifier_identity,
    )

    return WindowsInstallerProvider(
        configuration,
        runner=runner,
        platform_name=platform_name,
        version_verifier=version_verifier,
    )


def _validate_postgresql_directories(
    install_location: Path,
    data_directory: Path,
) -> tuple[Path, Path]:
    """Validate PostgreSQL program and data directory separation."""

    install_path = install_location.expanduser().resolve()
    data_path = data_directory.expanduser().resolve()

    if not install_path.is_absolute() or not data_path.is_absolute():
        raise ValueError(
            "PostgreSQL installation and data directories must be absolute."
        )

    normalized_install = os.path.normcase(str(install_path))
    normalized_data = os.path.normcase(str(data_path))

    try:
        common_path = os.path.commonpath(
            (normalized_install, normalized_data)
        )
    except ValueError:
        # Different Windows drives cannot overlap.
        common_path = None

    if common_path in {
        normalized_install,
        normalized_data,
    }:
        raise ValueError(
            "PostgreSQL program and data directories must be separate "
            "and must not contain one another."
        )

    return install_path, data_path


def create_postgresql_windows_provider(
    install_location: Path,
    data_directory: Path,
    *,
    runner: Callable,
    platform_name: str | None = None,
) -> WindowsInstallerProvider:
    """Create an interactive EDB PostgreSQL installer provider."""

    if not isinstance(install_location, Path):
        raise TypeError(
            "PostgreSQL installation location must be a pathlib.Path."
        )

    if not isinstance(data_directory, Path):
        raise TypeError(
            "PostgreSQL data directory must be a pathlib.Path."
        )

    install_location, data_directory = (
        _validate_postgresql_directories(
            install_location,
            data_directory,
        )
    )

    configuration = WindowsInstallerConfiguration(
        installer_arguments=(
            "--mode",
            "qt",
            "--prefix",
            str(install_location),
            "--datadir",
            str(data_directory),
        ),
        verification_executable=str(
            install_location / "bin" / "pg_config.exe"
        ),
        verification_arguments=("--version",),
        version_pattern=r"PostgreSQL\s+(\d+\.\d+(?:\.\d+)*)",
        install_location=install_location,
        timeout_seconds=3600,
        installer_mode="interactive",
        verification_identity="postgresql-pg-config-version",
    )

    return WindowsInstallerProvider(
        configuration,
        runner=runner,
        platform_name=platform_name,
    )
