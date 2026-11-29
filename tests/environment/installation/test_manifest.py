"""Tests for installation manifest management."""

import json

import pytest

from starfleet.environment.installation.manifest import (
    InstallationManifest,
    InstallationRecord,
    load_manifest,
    save_manifest,
    update_installation,
)


def create_record(
    installation_id: str = "docker-primary",
    component_id: str = "docker",
    version: str = "5.0.0",
) -> InstallationRecord:
    """Create a sample installation record."""

    return InstallationRecord(
        installation_id=installation_id,
        component_id=component_id,
        display_name="Docker Desktop",
        version=version,
        status="available",
        managed_by="external",
        install_location="C:/Program Files/Docker",
        data_location="D:/DockerData",
        detection_source="windows_registry",
    )


def test_missing_manifest_returns_empty_manifest(tmp_path) -> None:
    manifest = load_manifest(tmp_path / "manifest.json")

    assert manifest == InstallationManifest()


def test_manifest_can_be_saved_and_loaded(tmp_path) -> None:
    path = tmp_path / "manifest.json"
    original = InstallationManifest(installations=(create_record(),))

    save_manifest(path, original)

    assert load_manifest(path) == original


def test_manifest_creates_parent_directories(tmp_path) -> None:
    path = tmp_path / "data" / "config" / "manifest.json"

    save_manifest(path, InstallationManifest())

    assert path.is_file()


def test_update_replaces_same_installation() -> None:
    original = InstallationManifest(
        installations=(create_record(version="4.0.0"),),
    )

    updated = update_installation(
        original,
        create_record(version="5.0.0"),
    )

    assert len(updated.installations) == 1
    assert updated.installations[0].version == "5.0.0"


def test_update_preserves_different_installations_of_same_component() -> None:
    original = InstallationManifest(
        installations=(
            create_record(
                installation_id="python-system",
                component_id="python",
                version="3.15.2",
            ),
        ),
    )

    updated = update_installation(
        original,
        create_record(
            installation_id="python-venv",
            component_id="python",
            version="3.15.2",
        ),
    )

    assert len(updated.installations) == 2
    assert {record.installation_id for record in updated.installations} == {
        "python-system",
        "python-venv",
    }


def test_update_preserves_other_components() -> None:
    original = InstallationManifest(
        installations=(
            create_record(),
            create_record(
                installation_id="postgresql-primary",
                component_id="postgresql",
                version="18.0",
            ),
        ),
    )

    updated = update_installation(
        original,
        create_record(version="5.1.0"),
    )

    assert len(updated.installations) == 2


def test_invalid_managed_by_value_is_rejected() -> None:
    record = InstallationRecord(
        installation_id="docker-primary",
        component_id="docker",
        display_name="Docker",
        version=None,
        status="available",
        managed_by="unknown",
        install_location=None,
        data_location=None,
        detection_source="test",
    )

    with pytest.raises(ValueError):
        update_installation(InstallationManifest(), record)


def test_duplicate_installation_ids_are_rejected(tmp_path) -> None:
    record = create_record()
    manifest = InstallationManifest(installations=(record, record))

    with pytest.raises(ValueError, match="Duplicate installation ID"):
        save_manifest(tmp_path / "manifest.json", manifest)


def test_unsupported_schema_version_is_rejected(tmp_path) -> None:
    path = tmp_path / "manifest.json"

    path.write_text(
        json.dumps(
            {
                "schema_version": 999,
                "installations": [],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Unsupported manifest schema"):
        load_manifest(path)


def test_malformed_json_is_rejected(tmp_path) -> None:
    path = tmp_path / "manifest.json"
    path.write_text("{invalid json", encoding="utf-8")

    with pytest.raises(ValueError, match="Unable to read"):
        load_manifest(path)
