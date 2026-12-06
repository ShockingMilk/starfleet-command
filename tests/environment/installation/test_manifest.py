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


def test_schema_1_manifest_is_migrated_and_backed_up(tmp_path) -> None:
    path = tmp_path / "manifest.json"
    original = create_record()

    legacy_record = original.__dict__.copy()
    legacy_record.pop("config_references")

    legacy_data = {
        "schema_version": 1,
        "installations": [legacy_record],
    }

    original_content = json.dumps(legacy_data, indent=2)
    path.write_text(original_content, encoding="utf-8")

    migrated = load_manifest(path)

    assert migrated.schema_version == 2
    assert len(migrated.installations) == 1
    assert migrated.installations[0].config_references == ()

    backup_path = tmp_path / "manifest.json.schema-1.bak"
    assert backup_path.is_file()
    assert backup_path.read_text(encoding="utf-8") == original_content

    assert json.loads(path.read_text(encoding="utf-8"))["schema_version"] == 2


def test_schema_1_migration_does_not_overwrite_existing_backup(tmp_path) -> None:
    path = tmp_path / "manifest.json"
    legacy_record = create_record().__dict__.copy()
    legacy_record.pop("config_references")

    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "installations": [legacy_record],
            }
        ),
        encoding="utf-8",
    )

    backup_path = tmp_path / "manifest.json.schema-1.bak"
    backup_path.write_text("existing backup", encoding="utf-8")

    with pytest.raises(FileExistsError, match="backup already exists"):
        load_manifest(path)

    assert backup_path.read_text(encoding="utf-8") == "existing backup"
    assert json.loads(path.read_text(encoding="utf-8"))["schema_version"] == 1


def test_schema_1_migration_rejects_unknown_fields(tmp_path) -> None:
    path = tmp_path / "manifest.json"
    legacy_record = create_record().__dict__.copy()
    legacy_record.pop("config_references")
    legacy_record["unexpected"] = "must not be discarded"

    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "installations": [legacy_record],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="unknown fields"):
        load_manifest(path)

    assert not (tmp_path / "manifest.json.schema-1.bak").exists()


def test_current_schema_rejects_unknown_record_fields(tmp_path) -> None:
    path = tmp_path / "manifest.json"
    record = create_record().__dict__.copy()
    record["unexpected"] = "must not be discarded"

    path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "installations": [record],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Unknown installation record fields"):
        load_manifest(path)


def test_manifest_rejects_invalid_optional_field_types() -> None:
    record = create_record()
    invalid_record = InstallationRecord(
        installation_id=record.installation_id,
        component_id=record.component_id,
        display_name=record.display_name,
        version=123,
        status=record.status,
        managed_by=record.managed_by,
        install_location=record.install_location,
        data_location=record.data_location,
        detection_source=record.detection_source,
    )

    with pytest.raises(ValueError, match="version"):
        update_installation(InstallationManifest(), invalid_record)


def test_manifest_rejects_empty_config_references() -> None:
    record = InstallationRecord(
        installation_id="docker-primary",
        component_id="docker",
        display_name="Docker Desktop",
        version="5.0.0",
        status="available",
        managed_by="external",
        install_location="C:/Program Files/Docker",
        data_location=None,
        detection_source="windows_registry",
        config_references=("docker_config", ""),
    )

    with pytest.raises(ValueError, match="config reference"):
        update_installation(InstallationManifest(), record)


def test_manifest_rejects_boolean_schema_version(tmp_path) -> None:
    path = tmp_path / "manifest.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": True,
                "installations": [],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="schema_version"):
        load_manifest(path)
