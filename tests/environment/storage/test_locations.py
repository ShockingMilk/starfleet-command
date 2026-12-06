"""Tests for storage location configuration."""

from pathlib import Path

import pytest

from starfleet.environment.storage.locations import StorageLocations


def test_storage_locations_reject_path_outside_root(tmp_path):
    root = tmp_path / "application"
    outside = tmp_path / "outside"

    with pytest.raises(ValueError, match="inside"):
        StorageLocations(
            root=root,
            application_data=outside,
            database=root / "database",
            assets=root / "assets",
            backups=root / "backups",
            cache=root / "cache",
            logs=root / "logs",
        )


def test_storage_locations_reject_overlapping_children(tmp_path):
    root = tmp_path / "application"
    data = root / "data"

    with pytest.raises(ValueError, match="overlap"):
        StorageLocations(
            root=root,
            application_data=data,
            database=data / "database",
            assets=root / "assets",
            backups=root / "backups",
            cache=root / "cache",
            logs=root / "logs",
        )


def test_storage_locations_reject_duplicate_children(tmp_path):
    root = tmp_path / "application"
    shared = root / "shared"

    with pytest.raises(ValueError, match="overlap"):
        StorageLocations(
            root=root,
            application_data=shared,
            database=shared,
            assets=root / "assets",
            backups=root / "backups",
            cache=root / "cache",
            logs=root / "logs",
        )


def test_storage_locations_normalize_relative_root(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    locations = StorageLocations.from_root(Path("starfleet-data"))

    assert locations.root.is_absolute()
    assert locations.application_data == locations.root / "data"


def test_storage_locations_use_configured_root(tmp_path) -> None:
    locations = StorageLocations.from_root(tmp_path)

    assert locations.root == tmp_path
    assert locations.application_data == tmp_path / "data"
    assert locations.database == tmp_path / "database"
    assert locations.assets == tmp_path / "assets"
    assert locations.backups == tmp_path / "backups"
    assert locations.cache == tmp_path / "cache"
    assert locations.logs == tmp_path / "logs"


def test_storage_locations_do_not_create_directories(tmp_path) -> None:
    root = tmp_path / "starfleet"

    StorageLocations.from_root(root)

    assert not root.exists()


def test_all_locations_returns_configured_paths(tmp_path) -> None:
    locations = StorageLocations.from_root(tmp_path)

    assert locations.all_locations() == (
        tmp_path,
        tmp_path / "data",
        tmp_path / "database",
        tmp_path / "assets",
        tmp_path / "backups",
        tmp_path / "cache",
        tmp_path / "logs",
    )
