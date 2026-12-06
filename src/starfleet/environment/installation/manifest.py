"""Persistent installation manifest management."""

import json
import os
import shutil
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

MANIFEST_SCHEMA_VERSION = 2
SUPPORTED_LEGACY_SCHEMAS = {1}

_RECORD_FIELDS = {
    "installation_id",
    "component_id",
    "display_name",
    "version",
    "status",
    "managed_by",
    "install_location",
    "data_location",
    "detection_source",
    "config_references",
}

_LEGACY_RECORD_FIELDS = _RECORD_FIELDS - {"config_references"}


@dataclass(frozen=True)
class InstallationRecord:
    """Record describing one specific software installation."""

    installation_id: str
    component_id: str
    display_name: str
    version: str | None
    status: str
    managed_by: str
    install_location: str | None
    data_location: str | None
    detection_source: str
    config_references: tuple[str, ...] = ()


@dataclass(frozen=True)
class InstallationManifest:
    """Collection of installation records."""

    schema_version: int = MANIFEST_SCHEMA_VERSION
    installations: tuple[InstallationRecord, ...] = ()


def _validate_optional_string(field_name: str, value: Any) -> None:
    """Validate a nullable string field."""

    if value is not None and (not isinstance(value, str) or not value.strip()):
        raise ValueError(f"{field_name} must be a non-empty string or None.")


def _validate_record(record: InstallationRecord) -> None:
    """Validate an installation record before persistence."""

    if not isinstance(record, InstallationRecord):
        raise ValueError("Each installation must be an InstallationRecord.")

    required_fields = {
        "installation_id": record.installation_id,
        "component_id": record.component_id,
        "display_name": record.display_name,
        "status": record.status,
        "detection_source": record.detection_source,
    }

    for field_name, value in required_fields.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field_name} must be a non-empty string.")

    _validate_optional_string("version", record.version)
    _validate_optional_string("install_location", record.install_location)
    _validate_optional_string("data_location", record.data_location)

    if not isinstance(record.managed_by, str) or record.managed_by not in {
        "application",
        "external",
    }:
        raise ValueError("managed_by must be 'application' or 'external'.")

    if not isinstance(record.config_references, tuple):
        raise ValueError("config_references must be a tuple.")

    for reference in record.config_references:
        if not isinstance(reference, str) or not reference.strip():
            raise ValueError("Every config reference must be a non-empty string.")


def _validate_manifest(manifest: InstallationManifest) -> None:
    """Validate the complete manifest."""

    if not isinstance(manifest, InstallationManifest):
        raise ValueError("manifest must be an InstallationManifest.")

    if (
        isinstance(manifest.schema_version, bool)
        or not isinstance(manifest.schema_version, int)
        or manifest.schema_version != MANIFEST_SCHEMA_VERSION
    ):
        raise ValueError("Cannot process an unsupported manifest schema version.")

    if not isinstance(manifest.installations, tuple):
        raise ValueError("Manifest installations must be a tuple.")

    installation_ids: set[str] = set()

    for record in manifest.installations:
        _validate_record(record)

        if record.installation_id in installation_ids:
            raise ValueError(f"Duplicate installation ID: {record.installation_id}")

        installation_ids.add(record.installation_id)


def _record_from_dict(item: dict[str, Any]) -> InstallationRecord:
    """Build a record while rejecting unknown or missing fields."""

    unknown_fields = set(item) - _RECORD_FIELDS
    missing_fields = _RECORD_FIELDS - set(item)

    if unknown_fields:
        raise ValueError(f"Unknown installation record fields: {sorted(unknown_fields)}")

    if missing_fields:
        raise ValueError(f"Missing installation record fields: {sorted(missing_fields)}")

    references = item["config_references"]

    if not isinstance(references, list):
        raise ValueError("config_references must be a JSON list.")

    record = InstallationRecord(
        installation_id=item["installation_id"],
        component_id=item["component_id"],
        display_name=item["display_name"],
        version=item["version"],
        status=item["status"],
        managed_by=item["managed_by"],
        install_location=item["install_location"],
        data_location=item["data_location"],
        detection_source=item["detection_source"],
        config_references=tuple(references),
    )

    _validate_record(record)
    return record


def _backup_before_migration(path: Path) -> Path:
    """Create a non-overwriting backup of a legacy manifest."""

    backup_path = path.with_name(f"{path.name}.schema-1.bak")

    if backup_path.exists():
        raise FileExistsError(f"Manifest migration backup already exists: {backup_path}")

    shutil.copy2(path, backup_path)
    return backup_path


def _migrate_schema_1(
    data: dict[str, Any],
    path: Path,
) -> InstallationManifest:
    """Migrate schema 1 to schema 2 without discarding fields."""

    raw_installations = data.get("installations")

    if not isinstance(raw_installations, list):
        raise ValueError("Manifest installations must be a list.")

    migrated_records: list[InstallationRecord] = []

    for item in raw_installations:
        if not isinstance(item, dict):
            raise ValueError("Each installation record must be an object.")

        unknown_fields = set(item) - _LEGACY_RECORD_FIELDS

        if unknown_fields:
            raise ValueError(
                f"Cannot migrate a record with unknown fields: {sorted(unknown_fields)}"
            )

        missing_fields = _LEGACY_RECORD_FIELDS - set(item)

        if missing_fields:
            raise ValueError(
                f"Cannot migrate a record with missing fields: {sorted(missing_fields)}"
            )

        migrated_item = {
            **item,
            "config_references": [],
        }

        migrated_records.append(_record_from_dict(migrated_item))

    migrated_manifest = InstallationManifest(
        schema_version=MANIFEST_SCHEMA_VERSION,
        installations=tuple(migrated_records),
    )

    _validate_manifest(migrated_manifest)

    _backup_before_migration(path)
    save_manifest(path, migrated_manifest)

    return migrated_manifest


def load_manifest(path: Path) -> InstallationManifest:
    """Load an installation manifest, migrating supported older schemas."""

    path = Path(path)

    if not path.exists():
        return InstallationManifest()

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Unable to read installation manifest: {error}") from error

    if not isinstance(data, dict):
        raise ValueError("Installation manifest must contain a JSON object.")

    schema_version = data.get("schema_version")

    if isinstance(schema_version, bool) or not isinstance(schema_version, int):
        raise ValueError("Manifest schema_version must be an integer.")

    unknown_fields = set(data) - {"schema_version", "installations"}

    if unknown_fields:
        raise ValueError(f"Unknown manifest fields: {sorted(unknown_fields)}")

    if schema_version in SUPPORTED_LEGACY_SCHEMAS:
        return _migrate_schema_1(data, path)

    if schema_version != MANIFEST_SCHEMA_VERSION:
        raise ValueError(f"Unsupported manifest schema version: {schema_version!r}")

    unknown_fields = set(data) - {"schema_version", "installations"}

    if unknown_fields:
        raise ValueError(f"Unknown manifest fields: {sorted(unknown_fields)}")

    raw_installations = data.get("installations")

    if not isinstance(raw_installations, list):
        raise ValueError("Manifest installations must be a list.")

    records: list[InstallationRecord] = []

    for item in raw_installations:
        if not isinstance(item, dict):
            raise ValueError("Each installation record must be an object.")

        records.append(_record_from_dict(item))

    manifest = InstallationManifest(
        schema_version=schema_version,
        installations=tuple(records),
    )

    _validate_manifest(manifest)
    return manifest


def _sync_parent_directory(path: Path) -> None:
    """Best-effort directory metadata synchronization on POSIX."""

    if os.name == "nt":
        return

    flags = getattr(os, "O_DIRECTORY", 0) | os.O_RDONLY

    try:
        directory_fd = os.open(path, flags)
    except OSError:
        return

    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


def save_manifest(
    path: Path,
    manifest: InstallationManifest,
) -> None:
    """Save a manifest using an atomic file replacement."""

    path = Path(path)
    _validate_manifest(manifest)
    path.parent.mkdir(parents=True, exist_ok=True)

    serialized = json.dumps(
        asdict(manifest),
        indent=4,
        ensure_ascii=False,
    )

    temporary_path: Path | None = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            temporary_file.write(serialized)
            temporary_file.write("\n")
            temporary_file.flush()
            os.fsync(temporary_file.fileno())

        os.replace(temporary_path, path)
        temporary_path = None
        _sync_parent_directory(path.parent)

    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def update_installation(
    manifest: InstallationManifest,
    record: InstallationRecord,
) -> InstallationManifest:
    """Add or replace one installation using its unique installation ID."""

    _validate_manifest(manifest)
    _validate_record(record)

    updated_records = [
        existing
        for existing in manifest.installations
        if existing.installation_id != record.installation_id
    ]

    updated_records.append(record)

    updated_manifest = InstallationManifest(
        schema_version=manifest.schema_version,
        installations=tuple(updated_records),
    )

    _validate_manifest(updated_manifest)
    return updated_manifest
