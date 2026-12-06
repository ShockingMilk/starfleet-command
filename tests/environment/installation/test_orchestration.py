"""Tests for unified setup orchestration."""

import hashlib
from collections import namedtuple
from pathlib import Path

import pytest

from starfleet.environment.installation.approval import APPROVAL_PHRASE
from starfleet.environment.installation.artifacts import (
    PackageArtifact,
    VerifiedPackage,
)
from starfleet.environment.installation.dependencies import DependencySpec
from starfleet.environment.installation.downloads import (
    DownloadRecord,
    DownloadResult,
    DownloadSpec,
)
from starfleet.environment.installation.manifest import InstallationManifest
from starfleet.environment.installation.orchestration import run_setup
from starfleet.environment.installation.providers import (
    InstallationOutcome,
    InstallationProvider,
)

DiskUsage = namedtuple("DiskUsage", ("total", "used", "free"))


class SuccessfulProvider(InstallationProvider):
    """Provider that simulates a successful installation."""

    def install(self, item, package, destination):
        return InstallationOutcome(
            component_id=item.component_id,
            status="installed",
            version="1.0",
            install_location=str(destination / item.component_id),
            message="Test installation verified.",
        )


def create_dependency() -> DependencySpec:
    return DependencySpec(
        component_id="example",
        display_name="Example Software",
        category="required",
        minimum_version="1.0",
        estimated_download_bytes=100,
        estimated_install_bytes=200,
    )


def allow_storage(monkeypatch) -> None:
    monkeypatch.setattr(
        "starfleet.environment.storage.assessment.shutil.disk_usage",
        lambda path: DiskUsage(100_000, 10_000, 90_000),
    )


def create_spec() -> DownloadSpec:
    content = b"test package"

    return DownloadSpec(
        component_id="example",
        url="https://packages.example.com/example.bin",
        filename="example.bin",
        expected_sha256=hashlib.sha256(content).hexdigest(),
        expected_size_bytes=len(content),
        max_size_bytes=1024,
    )


def create_download_result(tmp_path: Path) -> DownloadResult:
    content = b"test package"
    package_path = tmp_path / "example.bin"
    package_path.parent.mkdir(parents=True, exist_ok=True)
    package_path.write_bytes(content)

    digest = hashlib.sha256(content).hexdigest()

    artifact = PackageArtifact(
        component_id="example",
        path=package_path,
        expected_sha256=digest,
        expected_size_bytes=len(content),
    )

    verified = VerifiedPackage(
        component_id="example",
        path=package_path,
        sha256=digest,
        size_bytes=len(content),
    )

    record = DownloadRecord(
        component_id="example",
        status="downloaded",
        source_host="packages.example.com",
        filename="example.bin",
        path=str(package_path),
        sha256=digest,
        size_bytes=len(content),
        message="Test package downloaded.",
    )

    return DownloadResult(
        record=record,
        artifact=artifact,
        verified_package=verified,
    )


def run_setup_for_test(
    tmp_path,
    monkeypatch,
    *,
    approval=None,
    download_service=None,
    providers=None,
    manifest_path=None,
    save_manifest_callback=None,
    provide_storage=True,
):
    if provide_storage:
        allow_storage(monkeypatch)

    if download_service is None:

        def download_service(**kwargs):
            return create_download_result(tmp_path / "packages")

    return run_setup(
        dependencies=(create_dependency(),),
        detections=(),
        destination=tmp_path / "application",
        package_directory=tmp_path / "packages",
        allowed_hosts={"packages.example.com"},
        package_specs={"example": create_spec()},
        providers=({"example": SuccessfulProvider()} if providers is None else providers),
        manifest=InstallationManifest(),
        approval_confirmation=approval,
        safety_reserve_bytes=100,
        download_service=download_service,
        manifest_path=manifest_path,
        save_manifest_callback=save_manifest_callback,
    )


def test_setup_requires_approval_before_download(
    tmp_path,
    monkeypatch,
) -> None:
    calls = []

    def downloader(**kwargs):
        calls.append(kwargs)
        return create_download_result(tmp_path / "packages")

    report = run_setup_for_test(
        tmp_path,
        monkeypatch,
        download_service=downloader,
    )

    assert report.status == "approval_required"
    assert calls == []
    assert report.execution is None


def test_setup_completes_successfully(
    tmp_path,
    monkeypatch,
) -> None:
    report = run_setup_for_test(
        tmp_path,
        monkeypatch,
        approval=APPROVAL_PHRASE,
    )

    assert report.status == "completed"
    assert report.completed_successfully
    assert len(report.successful_installations) == 1
    assert report.successful_installations[0].status == "installed"
    assert len(report.manifest.installations) == 1


def test_setup_records_download_failure_and_continues(
    tmp_path,
    monkeypatch,
) -> None:
    def failing_downloader(**kwargs):
        raise OSError("Simulated download failure")

    report = run_setup_for_test(
        tmp_path,
        monkeypatch,
        approval=APPROVAL_PHRASE,
        download_service=failing_downloader,
    )

    assert report.status == "partially_completed"
    assert len(report.failed_downloads) == 1
    assert report.failed_downloads[0].status == "failed"
    assert report.failed_installations[0].status == "failed"


def test_setup_can_save_updated_manifest(
    tmp_path,
    monkeypatch,
) -> None:
    saved = []

    def save_callback(manifest, path):
        saved.append((manifest, path))

    manifest_path = tmp_path / "manifest.json"

    report = run_setup_for_test(
        tmp_path,
        monkeypatch,
        approval=APPROVAL_PHRASE,
        manifest_path=manifest_path,
        save_manifest_callback=save_callback,
    )

    assert report.manifest_save_requested
    assert len(saved) == 1
    assert saved[0][0] == report.manifest
    assert saved[0][1] == manifest_path


def test_manifest_path_requires_save_callback(
    tmp_path,
    monkeypatch,
) -> None:
    with pytest.raises(ValueError, match="save callback"):
        run_setup_for_test(
            tmp_path,
            monkeypatch,
            approval=APPROVAL_PHRASE,
            manifest_path=tmp_path / "manifest.json",
        )


def test_setup_rejects_missing_provider(
    tmp_path,
    monkeypatch,
) -> None:
    report = run_setup_for_test(
        tmp_path,
        monkeypatch,
        approval=APPROVAL_PHRASE,
        providers={},
    )

    assert report.status == "partially_completed"
    assert report.failed_installations[0].status == "failed"
    assert (
        report.failed_installations[0].message
        == "Installation operation failed (LookupError)."
    )


def test_setup_rejects_missing_package_definition(
    tmp_path,
    monkeypatch,
) -> None:
    allow_storage(monkeypatch)

    report = run_setup(
        dependencies=(create_dependency(),),
        detections=(),
        destination=tmp_path / "application",
        package_directory=tmp_path / "packages",
        allowed_hosts={"packages.example.com"},
        package_specs={},
        providers={"example": SuccessfulProvider()},
        manifest=InstallationManifest(),
        approval_confirmation=APPROVAL_PHRASE,
        safety_reserve_bytes=100,
    )

    assert report.status == "partially_completed"
    assert report.failed_downloads[0].status == "failed"
    assert "No package definition" in report.failed_downloads[0].message


def test_setup_blocks_when_storage_is_insufficient(
    tmp_path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "starfleet.environment.storage.assessment.shutil.disk_usage",
        lambda path: DiskUsage(100_000, 99_999, 1),
    )

    calls = []

    def downloader(**kwargs):
        calls.append(kwargs)
        return create_download_result(tmp_path / "packages")

    report = run_setup_for_test(
        tmp_path,
        monkeypatch,
        approval=APPROVAL_PHRASE,
        download_service=downloader,
        provide_storage=False,
    )

    assert report.status == "blocked"
    assert calls == []
    assert report.execution is None


def test_invalid_approval_is_rejected(
    tmp_path,
    monkeypatch,
) -> None:
    with pytest.raises(ValueError, match="confirmation"):
        run_setup_for_test(
            tmp_path,
            monkeypatch,
            approval="not approved",
        )


def test_history_records_download_attempts(
    tmp_path,
    monkeypatch,
) -> None:
    history_path = tmp_path / "history.json"

    allow_storage(monkeypatch)

    report = run_setup(
        dependencies=(create_dependency(),),
        detections=(),
        destination=tmp_path / "application",
        package_directory=tmp_path / "packages",
        allowed_hosts={"packages.example.com"},
        package_specs={"example": create_spec()},
        providers={"example": SuccessfulProvider()},
        manifest=InstallationManifest(),
        approval_confirmation=APPROVAL_PHRASE,
        safety_reserve_bytes=100,
        history_path=history_path,
        download_service=lambda **kwargs: create_download_result(tmp_path / "packages"),
    )

    assert report.status == "completed"
    assert history_path.exists()
    assert "packages.example.com" in history_path.read_text(encoding="utf-8")


def test_setup_blocks_when_download_volume_is_insufficient(
    tmp_path,
    monkeypatch,
):
    import os

    application = tmp_path / "application"
    packages = tmp_path / "packages"
    application.mkdir()
    packages.mkdir()

    real_stat = os.stat

    class StatProxy:
        def __init__(self, result, device_id):
            self._result = result
            self.st_dev = device_id

        def __getattr__(self, name):
            return getattr(self._result, name)

    def fake_stat(path, *args, **kwargs):
        result = real_stat(path, *args, **kwargs)

        try:
            candidate = Path(path)
        except TypeError:
            return result

        if candidate == packages:
            return StatProxy(result, result.st_dev + 1)

        return result

    monkeypatch.setattr(
        "starfleet.environment.storage.assessment.os.stat",
        fake_stat,
    )

    def fake_disk_usage(path):
        if Path(path) == packages:
            return DiskUsage(100_000, 99_999, 1)

        return DiskUsage(100_000, 10_000, 90_000)

    monkeypatch.setattr(
        "starfleet.environment.storage.assessment.shutil.disk_usage",
        fake_disk_usage,
    )

    calls = []

    def downloader(**kwargs):
        calls.append(kwargs)
        return create_download_result(packages)

    report = run_setup(
        dependencies=(create_dependency(),),
        detections=(),
        destination=application,
        package_directory=packages,
        allowed_hosts={"packages.example.com"},
        package_specs={"example": create_spec()},
        providers={"example": SuccessfulProvider()},
        manifest=InstallationManifest(),
        approval_confirmation=APPROVAL_PHRASE,
        safety_reserve_bytes=100,
        download_service=downloader,
    )

    assert report.status == "blocked"
    assert calls == []
    assert report.execution is None
    assert not report.plan.storage_sufficient
    assert not report.plan.download_storage_assessment.sufficient_space
