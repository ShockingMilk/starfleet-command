"""Vendor-specific Windows installer configurations."""

import re
from collections.abc import Callable
from pathlib import Path

from starfleet.environment.installation.windows_provider import (
    WindowsInstallerConfiguration,
    WindowsInstallerProvider,
)


def detect_docker_desktop_version() -> str:
    """Read Docker Desktop's installed version from Windows uninstall records."""

    import winreg

    uninstall_key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"

    registry_roots = (
        winreg.HKEY_CURRENT_USER,
        winreg.HKEY_LOCAL_MACHINE,
    )

    registry_views = (
        winreg.KEY_WOW64_64KEY,
        winreg.KEY_WOW64_32KEY,
    )

    versions: list[str] = []

    for root in registry_roots:
        for view in registry_views:
            try:
                with winreg.OpenKey(
                    root,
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

                                if display_name.strip().casefold() != ("docker desktop"):
                                    continue

                                display_version = winreg.QueryValueEx(
                                    application_key,
                                    "DisplayVersion",
                                )[0]

                                if re.fullmatch(
                                    r"\d+\.\d+\.\d+",
                                    str(display_version),
                                ):
                                    versions.append(str(display_version))

                        except OSError:
                            continue

            except OSError:
                continue

    if not versions:
        raise FileNotFoundError("Docker Desktop was not found in Windows uninstall records.")

    return max(
        versions,
        key=lambda version: tuple(int(part) for part in version.split(".")),
    )


def create_docker_desktop_provider(
    install_location: Path,
    *,
    runner: Callable,
    platform_name: str | None = None,
    version_verifier: Callable[[], str] = detect_docker_desktop_version,
) -> WindowsInstallerProvider:
    """Create a per-user Docker Desktop installer provider."""

    configuration = WindowsInstallerConfiguration(
        installer_arguments=("install", "--user"),
        verification_executable="",
        verification_arguments=(),
        version_pattern=r"(\d+\.\d+\.\d+)",
        install_location=Path(install_location),
        timeout_seconds=3600,
    )

    return WindowsInstallerProvider(
        configuration,
        runner=runner,
        platform_name=platform_name,
        version_verifier=version_verifier,
    )


def create_postgresql_windows_provider(
    install_location: Path,
    data_directory: Path,
    *,
    runner: Callable,
    platform_name: str | None = None,
) -> WindowsInstallerProvider:
    """Create an interactive EDB PostgreSQL installer provider."""

    install_location = Path(install_location)
    data_directory = Path(data_directory)

    configuration = WindowsInstallerConfiguration(
        installer_arguments=(
            "--prefix",
            str(install_location),
            "--datadir",
            str(data_directory),
        ),
        verification_executable=str(install_location / "bin" / "pg_config.exe"),
        verification_arguments=("--version",),
        version_pattern=r"PostgreSQL\s+(\d+\.\d+)",
        install_location=install_location,
        timeout_seconds=3600,
    )

    return WindowsInstallerProvider(
        configuration,
        runner=runner,
        platform_name=platform_name,
    )
