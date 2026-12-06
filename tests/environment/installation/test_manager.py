"""Tests for environment manager integration."""

from starfleet.environment.discovery.models import SoftwareDetection
from starfleet.environment.installation.manager import (
    create_installation_id,
    refresh_installation_manifest,
    synchronize_discoveries,
)
from starfleet.environment.installation.manifest import (
    InstallationManifest,
    InstallationRecord,
    save_manifest,
)


def create_detection(
    component_id: str = "python",
    executable_path: str = "D:/Python/python.exe",
    install_location: str = "D:/Python",
    status: str = "available",
    version: str = "3.15.2",
) -> SoftwareDetection:
    """Create a sample software discovery result."""

    return SoftwareDetection(
        component_id=component_id,
        display_name="Python",
        status=status,
        version=version,
        executable_path=executable_path,
        install_location=install_location,
        detection_source="path",
        details=None,
    )


def test_installation_id_is_stable() -> None:
    first = create_detection()
    second = create_detection()

    assert create_installation_id(first) == create_installation_id(second)


def test_installation_id_distinguishes_install_locations() -> None:
    system_python = create_detection(
        executable_path="C:/Python/python.exe",
        install_location="C:/Python",
    )
    virtual_environment = create_detection(
        executable_path="D:/Project/.venv/Scripts/python.exe",
        install_location="D:/Project/.venv",
    )

    assert create_installation_id(system_python) != (create_installation_id(virtual_environment))


def test_synchronization_records_multiple_same_component_installations() -> None:
    detections = (
        create_detection(
            executable_path="C:/Python/python.exe",
            install_location="C:/Python",
        ),
        create_detection(
            executable_path="D:/Project/.venv/Scripts/python.exe",
            install_location="D:/Project/.venv",
        ),
    )

    manifest = synchronize_discoveries(
        InstallationManifest(),
        detections,
    )

    assert len(manifest.installations) == 2
    assert all(record.component_id == "python" for record in manifest.installations)


def test_not_detected_software_is_not_added() -> None:
    detection = create_detection(
        component_id="docker",
        executable_path="",
        install_location="",
        status="not_detected",
        version="",
    )

    manifest = synchronize_discoveries(
        InstallationManifest(),
        (detection,),
    )

    assert manifest.installations == ()


def test_existing_records_are_preserved_when_not_rediscovered() -> None:
    existing = InstallationRecord(
        installation_id="docker-existing",
        component_id="docker",
        display_name="Docker Desktop",
        version="5.0.0",
        status="available",
        managed_by="external",
        install_location="C:/Docker",
        data_location="D:/DockerData",
        detection_source="windows_registry",
        config_references=("docker_config",),
    )

    manifest = InstallationManifest(installations=(existing,))

    updated = synchronize_discoveries(
        manifest,
        (create_detection(),),
    )

    assert existing in updated.installations


def test_refresh_saves_manifest_explicitly(tmp_path) -> None:
    manifest_path = tmp_path / "config" / "manifest.json"

    updated = refresh_installation_manifest(
        manifest_path,
        (create_detection(),),
    )

    assert manifest_path.is_file()
    assert len(updated.installations) == 1


def test_refresh_preserves_existing_management_settings(tmp_path) -> None:
    manifest_path = tmp_path / "manifest.json"
    detection = create_detection()

    original = InstallationRecord(
        installation_id=create_installation_id(detection),
        component_id="python",
        display_name="Python",
        version="3.15.2",
        status="available",
        managed_by="application",
        install_location="D:/Python",
        data_location="D:/Starfleet/PythonData",
        detection_source="old_detection",
        config_references=("python_config",),
    )

    save_manifest(
        manifest_path,
        InstallationManifest(installations=(original,)),
    )

    updated = refresh_installation_manifest(
        manifest_path,
        (detection,),
    )

    record = updated.installations[0]

    assert record.managed_by == "application"
    assert record.data_location == "D:/Starfleet/PythonData"
    assert record.config_references == ("python_config",)
    assert record.detection_source == "path"


def test_discovery_reconciles_installation_record_and_preserves_settings() -> None:
    from starfleet.environment.installation.manager import (
        record_installation_outcomes,
    )
    from starfleet.environment.installation.providers import InstallationOutcome

    outcome = InstallationOutcome(
        component_id="python",
        status="installed",
        version="3.15.2",
        install_location="D:/Python",
        message="Installation completed and was verified.",
    )

    original = record_installation_outcomes(
        InstallationManifest(),
        (outcome,),
    )

    original_record = original.installations[0]

    configured_record = InstallationRecord(
        installation_id=original_record.installation_id,
        component_id=original_record.component_id,
        display_name=original_record.display_name,
        version=original_record.version,
        status=original_record.status,
        managed_by="application",
        install_location=original_record.install_location,
        data_location="D:/Starfleet/PythonData",
        detection_source=original_record.detection_source,
        config_references=("python_config",),
    )

    configured_manifest = InstallationManifest(
        installations=(configured_record,),
    )

    detection = create_detection(
        executable_path="D:/Python/python.exe",
        install_location="D:/Python",
    )

    updated = synchronize_discoveries(
        configured_manifest,
        (detection,),
    )

    assert len(updated.installations) == 1

    updated_record = updated.installations[0]

    assert updated_record.installation_id == create_installation_id(detection)
    assert updated_record.managed_by == "application"
    assert updated_record.data_location == "D:/Starfleet/PythonData"
    assert updated_record.config_references == ("python_config",)
    assert updated_record.detection_source == "path"
