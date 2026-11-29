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


def _normalize_location(value: str) -> str:
    """Normalize a location for stable installation identification."""

    return value.strip().replace("\\", "/").rstrip("/").casefold()


def create_installation_id(
    detection: SoftwareDetection,
) -> str:
    """Create a stable identifier for a specific installation."""

    identity = detection.executable_path or detection.install_location or detection.detection_source

    normalized_identity = _normalize_location(identity)

    identifier_source = f"{detection.component_id.casefold()}:{normalized_identity}"

    digest = hashlib.sha256(identifier_source.encode("utf-8")).hexdigest()[:20]

    return f"{detection.component_id}-{digest}"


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
    """Merge discovery results into a manifest without deleting old records.

    Software reported as not_detected is ignored. Existing records that
    are not present in the current discovery results are preserved.
    """

    updated_manifest = manifest

    existing_by_id = {record.installation_id: record for record in manifest.installations}

    for detection in detections:
        if detection.status == "not_detected":
            continue

        installation_id = create_installation_id(detection)
        existing = existing_by_id.get(installation_id)

        record = _to_installation_record(
            detection,
            existing=existing,
        )

        updated_manifest = update_installation(
            updated_manifest,
            record,
        )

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
    outcomes,
) -> InstallationManifest:
    """Record successful real installations in the manifest."""

    import hashlib

    updated_manifest = manifest

    for outcome in outcomes:
        if outcome.status != "installed":
            continue

        if not outcome.install_location:
            continue

        normalized_location = outcome.install_location.replace("\\", "/").rstrip("/").casefold()

        identity = f"{outcome.component_id.casefold()}:{normalized_location}"

        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]

        record = InstallationRecord(
            installation_id=f"{outcome.component_id}-{digest}",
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
