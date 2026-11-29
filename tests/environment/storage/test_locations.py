"""Tests for storage location configuration."""

from starfleet.environment.storage.locations import StorageLocations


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
