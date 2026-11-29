"""Persistent installation manifest management."""

import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

MANIFEST_SCHEMA_VERSION = 2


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


def _validate_record(record: InstallationRecord) -> None:
    """Validate an installation record before persistence."""

    required_fields = {
        "installation_id": record.installation_id,
        "component_id": record.component_id,
        "display_name": record.display_name,
        "status": record.status,
        "detection_source": record.detection_source,
    }

    for field_name, value in required_fields.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field_name} cannot be empty.")

    if record.managed_by not in {"application", "external"}:
        raise ValueError("managed_by must be 'application' or 'external'.")

    if not isinstance(record.config_references, tuple):
        raise ValueError("config_references must be a tuple.")


def _validate_manifest(manifest: InstallationManifest) -> None:
    """Validate the complete manifest."""

    if manifest.schema_version != MANIFEST_SCHEMA_VERSION:
        raise ValueError("Cannot process an unsupported manifest schema version.")

    installation_ids: set[str] = set()

    for record in manifest.installations:
        _validate_record(record)

        if record.installation_id in installation_ids:
            raise ValueError(f"Duplicate installation ID: {record.installation_id}")

        installation_ids.add(record.installation_id)


def load_manifest(path: Path) -> InstallationManifest:
    """Load an installation manifest from disk."""

    if not path.exists():
        return InstallationManifest()

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Unable to read installation manifest: {error}") from error

    if not isinstance(data, dict):
        raise ValueError("Installation manifest must contain a JSON object.")

    schema_version = data.get("schema_version")

    if schema_version != MANIFEST_SCHEMA_VERSION:
        raise ValueError(f"Unsupported manifest schema version: {schema_version!r}")

    raw_installations = data.get("installations", [])

    if not isinstance(raw_installations, list):
        raise ValueError("Manifest installations must be a list.")

    records: list[InstallationRecord] = []

    for item in raw_installations:
        if not isinstance(item, dict):
            raise ValueError("Each installation record must be an object.")

        try:
            record = InstallationRecord(
                installation_id=item["installation_id"],
                component_id=item["component_id"],
                display_name=item["display_name"],
                version=item.get("version"),
                status=item["status"],
                managed_by=item["managed_by"],
                install_location=item.get("install_location"),
                data_location=item.get("data_location"),
                detection_source=item["detection_source"],
                config_references=tuple(item.get("config_references", [])),
            )
        except (KeyError, TypeError) as error:
            raise ValueError(f"Invalid installation record: {error}") from error

        _validate_record(record)
        records.append(record)

    manifest = InstallationManifest(
        schema_version=schema_version,
        installations=tuple(records),
    )

    _validate_manifest(manifest)
    return manifest


def save_manifest(
    path: Path,
    manifest: InstallationManifest,
) -> None:
    """Save a manifest using an atomic file replacement."""

    _validate_manifest(manifest)
    path.parent.mkdir(parents=True, exist_ok=True)

    serialized = json.dumps(
        asdict(manifest),
        indent=4,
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

    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def update_installation(
    manifest: InstallationManifest,
    record: InstallationRecord,
) -> InstallationManifest:
    """Add or replace one installation using its unique installation ID."""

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
