"""Tests for environment discovery data models."""

from dataclasses import FrozenInstanceError

import pytest

from starfleet.environment.discovery.models import (
    MemoryInfo,
    StorageVolume,
    SystemInfo,
)


def test_storage_usage_percentage() -> None:
    volume = StorageVolume(
        name="Test",
        mount_point="/test",
        total_bytes=1000,
        used_bytes=250,
        free_bytes=750,
    )

    assert volume.usage_percent == 25.0


def test_storage_usage_handles_zero_capacity() -> None:
    volume = StorageVolume(
        name="Test",
        mount_point="/test",
        total_bytes=0,
        used_bytes=0,
        free_bytes=0,
    )

    assert volume.usage_percent == 0.0


def test_system_info_is_immutable() -> None:
    system = SystemInfo(
        operating_system="Windows",
        operating_system_version="Test",
        architecture="64bit",
        machine="TestMachine",
        python_version="3.14",
    )

    with pytest.raises(FrozenInstanceError):
        system.operating_system = "Linux"  # type: ignore[misc]


def test_memory_info_allows_unavailable_values() -> None:
    memory = MemoryInfo(
        total_bytes=None,
        available_bytes=None,
    )

    assert memory.total_bytes is None
    assert memory.available_bytes is None
