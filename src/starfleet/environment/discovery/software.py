"""Installed software discovery."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

from starfleet.environment.discovery.models import SoftwareDetection


def _read_windows_uninstall_entries() -> tuple[dict[str, str], ...]:
    """Read installed application records from the Windows registry."""

    if os.name != "nt":
        return ()

    import winreg

    registry_locations = (
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
        ),
        (
            winreg.HKEY_CURRENT_USER,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
        ),
    )

    entries: list[dict[str, str]] = []

    access_flags = winreg.KEY_READ
    access_flags_32 = access_flags | winreg.KEY_WOW64_32KEY
    access_flags_64 = access_flags | winreg.KEY_WOW64_64KEY

    for root, registry_path in registry_locations:
        for flags in (access_flags_64, access_flags_32):
            try:
                with winreg.OpenKey(root, registry_path, 0, flags) as uninstall_key:
                    subkey_count = winreg.QueryInfoKey(uninstall_key)[0]

                    for index in range(subkey_count):
                        try:
                            subkey_name = winreg.EnumKey(uninstall_key, index)

                            with winreg.OpenKey(uninstall_key, subkey_name) as app_key:
                                entry: dict[str, str] = {}

                                for value_name in (
                                    "DisplayName",
                                    "DisplayVersion",
                                    "InstallLocation",
                                    "Publisher",
                                ):
                                    try:
                                        value, _ = winreg.QueryValueEx(
                                            app_key,
                                            value_name,
                                        )

                                        if isinstance(value, str):
                                            entry[value_name] = value

                                    except OSError:
                                        continue

                                if entry.get("DisplayName"):
                                    entries.append(entry)

                        except OSError:
                            continue

            except OSError:
                continue

    return tuple(entries)


def _matches_component(
    component_id: str,
    display_name: str,
) -> bool:
    """Determine whether a registry display name matches a component."""

    name = display_name.lower()

    if component_id == "python":
        return name.startswith("python ")

    if component_id == "docker":
        return "docker desktop" in name

    if component_id == "postgresql":
        return "postgresql" in name

    return False


def _matching_registry_entries(
    component_id: str,
    entries: tuple[dict[str, str], ...],
) -> tuple[dict[str, str], ...]:
    """Return registry entries matching a software component."""

    return tuple(
        entry
        for entry in entries
        if _matches_component(
            component_id,
            entry.get("DisplayName", ""),
        )
    )


def _find_executable(
    executable_names: tuple[str, ...],
    registry_entries: tuple[dict[str, str], ...],
) -> str | None:
    """Find an executable through PATH or a known installation location."""

    for executable_name in executable_names:
        executable = shutil.which(executable_name)

        if executable:
            return str(Path(executable))

    for entry in registry_entries:
        install_location = entry.get("InstallLocation")

        if not install_location:
            continue

        install_path = Path(install_location)

        for executable_name in executable_names:
            candidates = (
                install_path / executable_name,
                install_path / "bin" / executable_name,
                install_path / "resources" / "bin" / executable_name,
            )

            for candidate in candidates:
                if candidate.is_file():
                    return str(candidate)

    return None


def _read_executable_version(executable_path: str) -> str | None:
    """Read an executable version using a bounded, shell-free command."""

    try:
        result = subprocess.run(
            [executable_path, "--version"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
            shell=False,
        )

    except OSError, subprocess.TimeoutExpired:
        return None

    if result.returncode != 0:
        return None

    output = result.stdout.strip() or result.stderr.strip()

    return output.splitlines()[0] if output else None


def _build_detection(
    component_id: str,
    display_name: str,
    executable_names: tuple[str, ...],
    registry_entries: tuple[dict[str, str], ...],
) -> SoftwareDetection:
    """Build a detection result for one software component."""

    executable_path = _find_executable(
        executable_names,
        registry_entries,
    )

    registry_entry = registry_entries[0] if registry_entries else {}

    install_location = registry_entry.get("InstallLocation")
    registry_version = registry_entry.get("DisplayVersion")

    if executable_path:
        version = _read_executable_version(executable_path)

        return SoftwareDetection(
            component_id=component_id,
            display_name=display_name,
            status="available",
            version=version or registry_version,
            executable_path=executable_path,
            install_location=install_location,
            detection_source=("path_and_registry" if registry_entries else "path"),
            details=(
                None
                if version or registry_version
                else "Executable found, but version could not be determined."
            ),
        )

    if registry_entries:
        return SoftwareDetection(
            component_id=component_id,
            display_name=display_name,
            status="installed_unavailable",
            version=registry_version,
            executable_path=None,
            install_location=install_location,
            detection_source="windows_registry",
            details="Installation record found, but no executable was located.",
        )

    return SoftwareDetection(
        component_id=component_id,
        display_name=display_name,
        status="not_detected",
        version=None,
        executable_path=None,
        install_location=None,
        detection_source="system_search",
        details="No installation record or executable was found.",
    )


def detect_installed_software() -> tuple[SoftwareDetection, ...]:
    """Discover Python, Docker, and PostgreSQL installations."""

    registry_entries = _read_windows_uninstall_entries()

    python_registry = _matching_registry_entries(
        "python",
        registry_entries,
    )
    docker_registry = _matching_registry_entries(
        "docker",
        registry_entries,
    )
    postgres_registry = _matching_registry_entries(
        "postgresql",
        registry_entries,
    )

    detections: list[SoftwareDetection] = [
        SoftwareDetection(
            component_id="python",
            display_name="Python (current interpreter)",
            status="available",
            version=sys.version.split()[0],
            executable_path=sys.executable,
            install_location=str(Path(sys.executable).parent),
            detection_source="current_interpreter",
            details="Python interpreter currently running this application.",
        )
    ]

    path_python = shutil.which("python")

    if path_python and Path(path_python).resolve() != Path(sys.executable).resolve():
        detections.append(
            SoftwareDetection(
                component_id="python",
                display_name="Python (PATH)",
                status="available",
                version=_read_executable_version(path_python),
                executable_path=str(Path(path_python)),
                install_location=str(Path(path_python).parent),
                detection_source="path",
                details="Additional Python executable found through PATH.",
            )
        )

    for entry in python_registry:
        install_location = entry.get("InstallLocation")

        if not install_location:
            continue

        executable = Path(install_location) / "python.exe"

        if not executable.is_file():
            continue

        executable_path = str(executable)

        if any(
            item.executable_path and Path(item.executable_path).resolve() == executable.resolve()
            for item in detections
        ):
            continue

        detections.append(
            SoftwareDetection(
                component_id="python",
                display_name=entry.get("DisplayName", "Python"),
                status="available",
                version=entry.get("DisplayVersion"),
                executable_path=executable_path,
                install_location=install_location,
                detection_source="windows_registry",
                details="Python installation found through the Windows registry.",
            )
        )

    detections.extend(
        (
            _build_detection(
                component_id="docker",
                display_name="Docker",
                executable_names=("docker.exe", "docker"),
                registry_entries=docker_registry,
            ),
            _build_detection(
                component_id="postgresql",
                display_name="PostgreSQL",
                executable_names=("psql.exe", "psql"),
                registry_entries=postgres_registry,
            ),
        )
    )

    return tuple(detections)
