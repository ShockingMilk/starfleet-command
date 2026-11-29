"""Tests for the environment discovery service."""

from starfleet.environment.discovery import service
from starfleet.environment.discovery.models import (
    EnvironmentReport,
    MemoryInfo,
    StorageVolume,
    SystemInfo,
)


def test_discover_environment_combines_results(monkeypatch) -> None:
    expected_system = SystemInfo(
        operating_system="Windows",
        operating_system_version="Test",
        architecture="64bit",
        machine="TestMachine",
        python_version="3.15",
    )

    expected_memory = MemoryInfo(
        total_bytes=16_000_000_000,
        available_bytes=8_000_000_000,
    )

    expected_storage = (
        StorageVolume(
            name="C:\\",
            mount_point="C:\\",
            total_bytes=500_000_000_000,
            used_bytes=200_000_000_000,
            free_bytes=300_000_000_000,
        ),
    )

    monkeypatch.setattr(
        service,
        "discover_system",
        lambda: expected_system,
    )

    monkeypatch.setattr(
        service,
        "discover_memory",
        lambda: expected_memory,
    )

    monkeypatch.setattr(
        service,
        "discover_storage_volumes",
        lambda: expected_storage,
    )

    monkeypatch.setattr(
        service,
        "detect_installed_software",
        lambda: (),
    )

    report = service.discover_environment()

    assert report == EnvironmentReport(
        system=expected_system,
        memory=expected_memory,
        storage_volumes=expected_storage,
        software=(),
    )
