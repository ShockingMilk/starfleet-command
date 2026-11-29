"""Tests for installed software discovery."""

from pathlib import Path

from starfleet.environment.discovery import software


def test_current_python_is_always_detected(monkeypatch) -> None:
    monkeypatch.setattr(
        software,
        "_read_windows_uninstall_entries",
        lambda: (),
    )
    monkeypatch.setattr(
        software.shutil,
        "which",
        lambda name: None,
    )

    detections = software.detect_installed_software()

    python_detections = [item for item in detections if item.component_id == "python"]

    assert len(python_detections) >= 1
    assert python_detections[0].status == "available"
    assert python_detections[0].version is not None
    assert python_detections[0].executable_path is not None


def test_registry_installation_without_executable_is_unavailable(
    monkeypatch,
) -> None:
    registry_entries = (
        {
            "DisplayName": "Docker Desktop",
            "DisplayVersion": "5.0.0",
            "InstallLocation": "",
        },
    )

    monkeypatch.setattr(
        software,
        "_read_windows_uninstall_entries",
        lambda: registry_entries,
    )
    monkeypatch.setattr(
        software.shutil,
        "which",
        lambda name: None,
    )

    detections = software.detect_installed_software()

    docker = next(item for item in detections if item.component_id == "docker")

    assert docker.status == "installed_unavailable"
    assert docker.version == "5.0.0"
    assert docker.executable_path is None


def test_executable_found_on_path_is_available(monkeypatch) -> None:
    monkeypatch.setattr(
        software,
        "_read_windows_uninstall_entries",
        lambda: (),
    )

    def fake_which(name: str) -> str | None:
        if name == "docker.exe":
            return "C:/Docker/docker.exe"

        return None

    monkeypatch.setattr(
        software.shutil,
        "which",
        fake_which,
    )
    monkeypatch.setattr(
        software,
        "_read_executable_version",
        lambda path: "Docker version 5.0.0",
    )

    detections = software.detect_installed_software()

    docker = next(item for item in detections if item.component_id == "docker")

    assert docker.status == "available"
    assert docker.version == "Docker version 5.0.0"
    assert docker.executable_path == str(Path("C:/Docker/docker.exe"))


def test_missing_software_is_reported_as_not_detected(monkeypatch) -> None:
    monkeypatch.setattr(
        software,
        "_read_windows_uninstall_entries",
        lambda: (),
    )
    monkeypatch.setattr(
        software.shutil,
        "which",
        lambda name: None,
    )

    detections = software.detect_installed_software()

    docker = next(item for item in detections if item.component_id == "docker")
    postgres = next(item for item in detections if item.component_id == "postgresql")

    assert docker.status == "not_detected"
    assert postgres.status == "not_detected"


def test_version_detection_uses_bounded_shell_free_execution(
    monkeypatch,
) -> None:
    captured_arguments = {}

    class FakeResult:
        returncode = 0
        stdout = "PostgreSQL 18.0"
        stderr = ""

    def fake_run(command, **kwargs):
        captured_arguments["command"] = command
        captured_arguments.update(kwargs)
        return FakeResult()

    monkeypatch.setattr(
        software.subprocess,
        "run",
        fake_run,
    )

    version = software._read_executable_version(
        "C:/PostgreSQL/bin/psql.exe",
    )

    assert version == "PostgreSQL 18.0"
    assert captured_arguments["timeout"] == 3
    assert captured_arguments["shell"] is False
    assert captured_arguments["command"] == [
        "C:/PostgreSQL/bin/psql.exe",
        "--version",
    ]
