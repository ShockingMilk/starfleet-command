"""Integration between environment discovery and the installation manifest."""

import hashlib
from collections.abc import Iterable
from pathlib import Path

from starfleet.environment.discovery.models import SoftwareDetection
from starfleet.environment.discovery.software import (
    detect_installed_software,
)
from starfleet.environment.installation.manifest import (
    InstallationManifest,
    InstallationRecord,
    load_manifest,
    save_manifest,
    update_installation,
)
from starfleet.environment.installation.providers import InstallationOutcome


def _normalize_location(value: str) -> str:
    """Normalize a location for stable installation identification."""

    return value.strip().replace("\\", "/").rstrip("/").casefold()


def _installation_id(component_id: str, identity: str) -> str:
    """Build a stable ID from a component and normalized identity."""

    normalized_identity = _normalize_location(identity)
    identifier_source = f"{component_id.casefold()}:{normalized_identity}"
    digest = hashlib.sha256(identifier_source.encode("utf-8")).hexdigest()[:20]

    return f"{component_id}-{digest}"


def create_installation_id(
    detection: SoftwareDetection,
) -> str:
    """Create a stable identifier for a specific discovered installation."""

    identity = detection.executable_path or detection.install_location or detection.detection_source

    return _installation_id(detection.component_id, identity)


def _find_existing_record(
    manifest: InstallationManifest,
    detection: SoftwareDetection,
) -> InstallationRecord | None:
    """Find an existing record by ID or component and installation location."""

    installation_id = create_installation_id(detection)

    for record in manifest.installations:
        if record.installation_id == installation_id:
            return record

    if not detection.install_location:
        return None

    target_location = _normalize_location(detection.install_location)

    matches = [
        record
        for record in manifest.installations
        if record.component_id.casefold() == detection.component_id.casefold()
        and record.install_location
        and _normalize_location(record.install_location) == target_location
    ]

    # Only use location matching when it identifies one unambiguous record.
    return matches[0] if len(matches) == 1 else None


def _to_installation_record(
    detection: SoftwareDetection,
    existing: InstallationRecord | None = None,
) -> InstallationRecord:
    """Convert a discovery result into a manifest record."""

    return InstallationRecord(
        installation_id=create_installation_id(detection),
        component_id=detection.component_id,
        display_name=detection.display_name,
        version=detection.version,
        status=detection.status,
        managed_by=(existing.managed_by if existing else "external"),
        install_location=detection.install_location,
        data_location=(existing.data_location if existing else None),
        detection_source=detection.detection_source,
        config_references=(existing.config_references if existing else ()),
    )


def synchronize_discoveries(
    manifest: InstallationManifest,
    detections: Iterable[SoftwareDetection],
) -> InstallationManifest:
    """Merge discovery results without deleting unrelated manifest records.

    Software reported as not_detected is ignored. Existing records that
    are not present in the current discovery results are preserved.
    """

    updated_manifest = manifest

    for detection in detections:
        if detection.status == "not_detected":
            continue

        existing = _find_existing_record(updated_manifest, detection)
        record = _to_installation_record(detection, existing=existing)

        if existing is not None and existing.installation_id != record.installation_id:
            # Replace the old identity with the discovery identity while
            # preserving the existing management settings.
            updated_manifest = InstallationManifest(
                schema_version=updated_manifest.schema_version,
                installations=tuple(
                    item
                    for item in updated_manifest.installations
                    if item.installation_id != existing.installation_id
                ),
            )

        updated_manifest = update_installation(updated_manifest, record)

    return updated_manifest


def refresh_installation_manifest(
    manifest_path: Path,
    detections: Iterable[SoftwareDetection],
) -> InstallationManifest:
    """Merge discovery results and explicitly save the manifest."""

    current_manifest = load_manifest(manifest_path)

    updated_manifest = synchronize_discoveries(
        current_manifest,
        detections,
    )

    save_manifest(manifest_path, updated_manifest)

    return updated_manifest


def discover_and_refresh_manifest(
    manifest_path: Path,
) -> InstallationManifest:
    """Discover installed software and explicitly refresh its manifest."""

    detections = detect_installed_software()

    return refresh_installation_manifest(
        manifest_path,
        detections,
    )


def record_installation_outcomes(
    manifest: InstallationManifest,
    outcomes: Iterable[InstallationOutcome],
) -> InstallationManifest:
    """Record successful real installations in the manifest."""

    updated_manifest = manifest

    for outcome in outcomes:
        if outcome.status != "installed":
            continue

        if not outcome.install_location:
            continue

        installation_id = _installation_id(
            outcome.component_id,
            outcome.install_location,
        )

        record = InstallationRecord(
            installation_id=installation_id,
            component_id=outcome.component_id,
            display_name=outcome.component_id.replace("_", " ").title(),
            version=outcome.version,
            status="available",
            managed_by="application",
            install_location=outcome.install_location,
            data_location=None,
            detection_source="installation",
        )

        updated_manifest = update_installation(
            updated_manifest,
            record,
        )

    return updated_manifest
