"""Tests for storage discovery."""

from collections import namedtuple
from pathlib import Path

from starfleet.environment.discovery import storage
from starfleet.environment.discovery.models import StorageVolume


def test_candidate_mount_points_are_discovered(monkeypatch) -> None:
    test_mount = str(Path("/test"))

    monkeypatch.setattr(
        storage,
        "_candidate_mount_points",
        lambda: [test_mount],
    )

    monkeypatch.setattr(
        storage.Path,
        "exists",
        lambda self: True,
    )

    monkeypatch.setattr(
        storage.Path,
        "stat",
        lambda self: namedtuple("Stat", ["st_dev"])(1),
    )

    monkeypatch.setattr(
        storage.shutil,
        "disk_usage",
        lambda path: namedtuple(
            "DiskUsage",
            ["total", "used", "free"],
        )(1000, 400, 600),
    )

    volumes = storage.discover_storage_volumes()

    assert len(volumes) == 1
    assert volumes[0] == StorageVolume(
        name=test_mount,
        mount_point=test_mount,
        total_bytes=1000,
        used_bytes=400,
        free_bytes=600,
    )


def test_duplicate_filesystems_are_not_reported_twice(monkeypatch) -> None:
    monkeypatch.setattr(
        storage,
        "_candidate_mount_points",
        lambda: ["/first", "/second"],
    )

    monkeypatch.setattr(
        storage.Path,
        "exists",
        lambda self: True,
    )

    monkeypatch.setattr(
        storage.Path,
        "stat",
        lambda self: namedtuple("Stat", ["st_dev"])(1),
    )

    monkeypatch.setattr(
        storage.shutil,
        "disk_usage",
        lambda path: namedtuple(
            "DiskUsage",
            ["total", "used", "free"],
        )(1000, 400, 600),
    )

    volumes = storage.discover_storage_volumes()

    assert len(volumes) == 1
