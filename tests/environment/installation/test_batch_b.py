"""Regression tests for installation approval and orchestration safeguards."""

import hashlib
from collections import namedtuple
from dataclasses import replace

import pytest

from starfleet.environment.discovery.models import SoftwareDetection
from starfleet.environment.installation.approval import (
    APPROVAL_PHRASE,
    approve_installation_plan,
    fingerprint_plan,
    validate_approval,
)
from starfleet.environment.installation.artifacts import PackageArtifact
from starfleet.environment.installation.dependencies import DependencySpec
from starfleet.environment.installation.downloads import (
    DownloadSpec,
)
from starfleet.environment.installation.execution import (
    execute_installation_plan,
)
from starfleet.environment.installation.manifest import InstallationManifest
from starfleet.environment.installation.orchestration import run_setup
from starfleet.environment.installation.planning import (
    create_installation_plan,
)
from starfleet.environment.installation.providers import (
    InstallationOutcome,
    InstallationProvider,
    SimulatedInstallationProvider,
)

DiskUsage = namedtuple("DiskUsage", ("total", "used", "free"))


def allow_storage(monkeypatch, free_bytes=100_000):
    """Provide predictable disk capacity."""

    monkeypatch.setattr(
        "starfleet.environment.storage.assessment.shutil.disk_usage",
        lambda path: DiskUsage(
            200_000,
            200_000 - free_bytes,
            free_bytes,
        ),
    )


def make_dependency():
    return DependencySpec(
        component_id="example",
        display_name="Example Software",
        category="required",
        minimum_version="2.0",
        estimated_download_bytes=100,
        estimated_install_bytes=200,
    )


def make_detection(version="1.0"):
    return SoftwareDetection(
        component_id="example",
        display_name="Example Software",
        status="available",
        version=version,
        executable_path="D:/Example/example.exe",
        install_location="D:/Example",
        detection_source="test",
        details=None,
    )


def make_plan(tmp_path, monkeypatch, *, version=None, allow_upgrades=False):
    allow_storage(monkeypatch)

    detections = () if version is None else (make_detection(version),)

    return create_installation_plan(
        dependencies=(make_dependency(),),
        detections=detections,
        destination=tmp_path / "application",
        safety_reserve_bytes=100,
        allow_upgrades=allow_upgrades,
    )


def make_package(tmp_path):
    content = b"test package"
    path = tmp_path / "example.bin"
    path.write_bytes(content)

    return PackageArtifact(
        component_id="example",
        path=path,
        expected_sha256=hashlib.sha256(content).hexdigest(),
        expected_size_bytes=len(content),
    )


def make_download_spec():
    return DownloadSpec(
        component_id="example",
        url="https://packages.example.com/example.bin",
        filename="example.bin",
        expected_sha256=hashlib.sha256(b"test package").hexdigest(),
        expected_size_bytes=len(b"test package"),
        max_size_bytes=1024,
    )


class ConfigurableProvider(InstallationProvider):
    """Provider with an approval identity that reflects its configuration."""

    def __init__(self, mode):
        self.mode = mode

    def approval_identity(self):
        return f"test-provider:{self.mode}"

    def install(self, item, package, destination):
        return InstallationOutcome(
            component_id=item.component_id,
            status="installed",
            version=item.minimum_version,
            install_location=str(destination / item.component_id),
            message="Test installation completed.",
        )


def test_context_changes_invalidate_approval(tmp_path, monkeypatch):
    plan = make_plan(tmp_path, monkeypatch)

    original_context = {
        "package": "example.bin",
        "checksum": "a" * 64,
    }
    changed_context = {
        "package": "example.bin",
        "checksum": "b" * 64,
    }

    approval = approve_installation_plan(
        plan,
        APPROVAL_PHRASE,
        context=original_context,
    )

    assert validate_approval(plan, approval, original_context)
    assert not validate_approval(plan, approval, changed_context)


def test_fingerprint_changes_when_upgrade_policy_changes(tmp_path, monkeypatch):
    plan = make_plan(tmp_path, monkeypatch)

    changed_plan = replace(plan, upgrades_allowed=True)

    assert fingerprint_plan(plan) != fingerprint_plan(changed_plan)


@pytest.mark.parametrize(
    "version",
    [
        "3.15.2junk",
        "v3.15.2",
        "3.15.2rc1",
        "custom-build",
    ],
)
def test_ambiguous_version_requires_review(tmp_path, monkeypatch, version):
    allow_storage(monkeypatch)

    plan = create_installation_plan(
        dependencies=(make_dependency(),),
        detections=(make_detection(version),),
        destination=tmp_path,
        safety_reserve_bytes=100,
    )

    assert plan.items[0].status == "review_required"
    assert not plan.ready_for_approval


def test_upgrade_is_not_approved_by_default(tmp_path, monkeypatch):
    plan = make_plan(
        tmp_path,
        monkeypatch,
        version="1.0",
    )

    assert plan.requires_upgrade
    assert not plan.upgrades_allowed
    assert not plan.ready_for_approval

    with pytest.raises(ValueError, match="upgrade"):
        approve_installation_plan(plan, APPROVAL_PHRASE)


def test_upgrade_can_be_explicitly_authorized(tmp_path, monkeypatch):
    plan = make_plan(
        tmp_path,
        monkeypatch,
        version="1.0",
        allow_upgrades=True,
    )

    assert plan.requires_upgrade
    assert plan.upgrades_allowed
    assert plan.ready_for_approval

    approval = approve_installation_plan(plan, APPROVAL_PHRASE)

    assert validate_approval(plan, approval)


def test_execution_does_not_claim_execution_without_package(
    tmp_path,
    monkeypatch,
):
    plan = make_plan(tmp_path, monkeypatch)
    approval = approve_installation_plan(plan, APPROVAL_PHRASE)

    report = execute_installation_plan(
        plan,
        approval,
        SimulatedInstallationProvider(),
        {},
    )

    assert report.executed is False
    assert report.results[0].status == "failed"


def test_execution_rejects_changed_approval_context(
    tmp_path,
    monkeypatch,
):
    plan = make_plan(tmp_path, monkeypatch)

    approval = approve_installation_plan(
        plan,
        APPROVAL_PHRASE,
        context={"package": "original.bin"},
    )

    with pytest.raises(PermissionError):
        execute_installation_plan(
            plan,
            approval,
            SimulatedInstallationProvider(),
            {"example": make_package(tmp_path)},
            approval_context={"package": "changed.bin"},
        )


def test_setup_blocks_upgrade_without_explicit_permission(
    tmp_path,
    monkeypatch,
):
    allow_storage(monkeypatch)

    report = run_setup(
        dependencies=(make_dependency(),),
        detections=(make_detection("1.0"),),
        destination=tmp_path / "application",
        package_directory=tmp_path / "packages",
        allowed_hosts={"packages.example.com"},
        package_specs={"example": make_download_spec()},
        providers={"example": ConfigurableProvider("default")},
        manifest=InstallationManifest(),
        approval_confirmation=APPROVAL_PHRASE,
        safety_reserve_bytes=100,
    )

    assert report.status == "blocked"
    assert report.downloads == ()
    assert report.execution is None
    assert "upgrades" in report.message.lower()


def test_setup_includes_explicitly_authorized_upgrade(
    tmp_path,
    monkeypatch,
):
    allow_storage(monkeypatch)
    download_calls = []

    def downloader(**kwargs):
        download_calls.append(kwargs)
        return type(
            "DownloadResultStub",
            (),
            {
                "artifact": make_package(tmp_path),
                "record": type(
                    "DownloadRecordStub",
                    (),
                    {
                        "component_id": "example",
                        "status": "downloaded",
                        "source_host": "packages.example.com",
                        "filename": "example.bin",
                        "path": str(tmp_path / "example.bin"),
                        "sha256": hashlib.sha256(b"test package").hexdigest(),
                        "size_bytes": len(b"test package"),
                        "message": "Test download.",
                    },
                )(),
            },
        )()

    report = run_setup(
        dependencies=(make_dependency(),),
        detections=(make_detection("1.0"),),
        destination=tmp_path / "application",
        package_directory=tmp_path / "packages",
        allowed_hosts={"packages.example.com"},
        package_specs={"example": make_download_spec()},
        providers={"example": ConfigurableProvider("upgrade-enabled")},
        manifest=InstallationManifest(),
        approval_confirmation=APPROVAL_PHRASE,
        safety_reserve_bytes=100,
        download_service=downloader,
        allow_upgrades=True,
    )

    assert len(download_calls) == 1
    assert report.plan.upgrades_allowed
    assert report.execution is not None
    assert report.successful_installations


def test_manifest_callback_is_validated_before_download(
    tmp_path,
    monkeypatch,
):
    allow_storage(monkeypatch)
    download_calls = []

    def downloader(**kwargs):
        download_calls.append(kwargs)
        raise AssertionError("Downloader should not be called.")

    with pytest.raises(ValueError, match="save callback"):
        run_setup(
            dependencies=(make_dependency(),),
            detections=(),
            destination=tmp_path / "application",
            package_directory=tmp_path / "packages",
            allowed_hosts={"packages.example.com"},
            package_specs={"example": make_download_spec()},
            providers={"example": ConfigurableProvider("default")},
            manifest=InstallationManifest(),
            approval_confirmation=APPROVAL_PHRASE,
            safety_reserve_bytes=100,
            manifest_path=tmp_path / "manifest.json",
            download_service=downloader,
        )

    assert download_calls == []


def test_provider_configuration_changes_approval_identity():
    first = ConfigurableProvider("standard")
    second = ConfigurableProvider("custom")

    assert first.approval_identity() != second.approval_identity()
