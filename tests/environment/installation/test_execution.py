"""Tests for controlled installation execution."""

import hashlib
from collections import namedtuple
from pathlib import Path

import pytest

from starfleet.environment.installation.approval import (
    APPROVAL_PHRASE,
    approve_installation_plan,
)
from starfleet.environment.installation.artifacts import (
    PackageArtifact,
    VerifiedPackage,
)
from starfleet.environment.installation.dependencies import DependencySpec
from starfleet.environment.installation.execution import (
    execute_installation_plan,
)
from starfleet.environment.installation.manager import (
    record_installation_outcomes,
)
from starfleet.environment.installation.manifest import InstallationManifest
from starfleet.environment.installation.planning import (
    create_installation_plan,
)
from starfleet.environment.installation.providers import (
    InstallationOutcome,
    InstallationProvider,
    SimulatedInstallationProvider,
)

DiskUsage = namedtuple("DiskUsage", ("total", "used", "free"))


def create_plan(tmp_path, monkeypatch):
    """Create a plan that requires an installation."""

    monkeypatch.setattr(
        "starfleet.environment.storage.assessment.shutil.disk_usage",
        lambda path: DiskUsage(20_000, 5_000, 15_000),
    )

    dependency = DependencySpec(
        component_id="example",
        display_name="Example Software",
        category="required",
        minimum_version="1.0",
        estimated_download_bytes=100,
        estimated_install_bytes=200,
    )

    return create_installation_plan(
        dependencies=(dependency,),
        detections=(),
        destination=tmp_path,
        safety_reserve_bytes=100,
    )


def create_package(tmp_path) -> PackageArtifact:
    """Create a verified test package."""

    path = tmp_path / "example-installer.bin"
    content = b"test installer package"
    path.write_bytes(content)

    return PackageArtifact(
        component_id="example",
        path=path,
        expected_sha256=hashlib.sha256(content).hexdigest(),
        expected_size_bytes=len(content),
    )


def test_simulated_provider_does_not_install_software(
    tmp_path,
    monkeypatch,
) -> None:
    plan = create_plan(tmp_path, monkeypatch)
    approval = approve_installation_plan(plan, APPROVAL_PHRASE)

    report = execute_installation_plan(
        plan=plan,
        approval=approval,
        provider=SimulatedInstallationProvider(),
        artifacts={"example": create_package(tmp_path)},
    )

    assert report.executed is True
    assert report.results[0].status == "simulated"
    assert "no software was installed" in report.results[0].message


def test_execution_requires_valid_approval(
    tmp_path,
    monkeypatch,
) -> None:
    plan = create_plan(tmp_path, monkeypatch)

    from starfleet.environment.installation.approval import (
        InstallationApproval,
    )

    invalid_approval = InstallationApproval(
        plan_fingerprint="invalid",
        approved=True,
    )

    with pytest.raises(PermissionError):
        execute_installation_plan(
            plan,
            invalid_approval,
            SimulatedInstallationProvider(),
            {"example": create_package(tmp_path)},
        )


def test_execution_rechecks_storage(
    tmp_path,
    monkeypatch,
) -> None:
    plan = create_plan(tmp_path, monkeypatch)
    approval = approve_installation_plan(plan, APPROVAL_PHRASE)

    monkeypatch.setattr(
        "starfleet.environment.storage.assessment.shutil.disk_usage",
        lambda path: DiskUsage(20_000, 19_900, 100),
    )

    with pytest.raises(OSError, match="storage"):
        execute_installation_plan(
            plan,
            approval,
            SimulatedInstallationProvider(),
            {"example": create_package(tmp_path)},
        )


def test_missing_package_returns_failed_result(
    tmp_path,
    monkeypatch,
) -> None:
    plan = create_plan(tmp_path, monkeypatch)
    approval = approve_installation_plan(plan, APPROVAL_PHRASE)

    report = execute_installation_plan(
        plan,
        approval,
        SimulatedInstallationProvider(),
        {},
    )

    assert report.results[0].status == "failed"
    assert "No installation package" in report.results[0].message


def test_wrong_component_package_is_rejected(
    tmp_path,
    monkeypatch,
) -> None:
    plan = create_plan(tmp_path, monkeypatch)
    approval = approve_installation_plan(plan, APPROVAL_PHRASE)

    package = create_package(tmp_path)

    wrong_package = PackageArtifact(
        component_id="different",
        path=package.path,
        expected_sha256=package.expected_sha256,
        expected_size_bytes=package.expected_size_bytes,
    )

    report = execute_installation_plan(
        plan,
        approval,
        SimulatedInstallationProvider(),
        {"example": wrong_package},
    )

    assert report.results[0].status == "failed"
    assert report.results[0].message == "Installation operation failed (ValueError)."


def test_simulated_result_does_not_update_manifest(
    tmp_path,
    monkeypatch,
) -> None:
    plan = create_plan(tmp_path, monkeypatch)
    approval = approve_installation_plan(plan, APPROVAL_PHRASE)

    report = execute_installation_plan(
        plan,
        approval,
        SimulatedInstallationProvider(),
        {"example": create_package(tmp_path)},
    )

    manifest = record_installation_outcomes(
        InstallationManifest(),
        report.results,
    )

    assert manifest.installations == ()


def test_real_success_result_can_update_manifest() -> None:
    outcome = InstallationOutcome(
        component_id="example",
        status="installed",
        version="1.0",
        install_location="D:/Starfleet/example",
        message="Installation completed and was verified.",
    )

    manifest = record_installation_outcomes(
        InstallationManifest(),
        (outcome,),
    )

    assert len(manifest.installations) == 1
    assert manifest.installations[0].component_id == "example"
    assert manifest.installations[0].managed_by == "application"
    assert manifest.installations[0].status == "available"


def test_failed_result_does_not_update_manifest() -> None:
    outcome = InstallationOutcome(
        component_id="example",
        status="failed",
        version=None,
        install_location=None,
        message="Installation failed.",
    )

    manifest = record_installation_outcomes(
        InstallationManifest(),
        (outcome,),
    )

    assert manifest.installations == ()


class StubInstallationProvider(InstallationProvider):
    """Provider that returns a controlled result for regression testing."""

    def __init__(self, outcome: InstallationOutcome) -> None:
        self.outcome = outcome

    def install(
        self,
        item,
        package: VerifiedPackage,
        destination: Path,
    ) -> InstallationOutcome:
        return self.outcome


def execute_with_stub_provider(
    tmp_path,
    monkeypatch,
    outcome: InstallationOutcome,
):
    """Execute a plan using a provider with a predetermined outcome."""

    plan = create_plan(tmp_path, monkeypatch)
    approval = approve_installation_plan(plan, APPROVAL_PHRASE)

    provider = StubInstallationProvider(outcome)

    return execute_installation_plan(
        plan=plan,
        approval=approval,
        provider=provider,
        artifacts={"example": create_package(tmp_path)},
    )


def test_provider_cannot_claim_installation_is_already_satisfied(
    tmp_path,
    monkeypatch,
) -> None:
    outcome = InstallationOutcome(
        component_id="example",
        status="already_satisfied",
        version="1.0",
        install_location="D:/Starfleet/example",
        message="Already installed.",
    )

    report = execute_with_stub_provider(
        tmp_path,
        monkeypatch,
        outcome,
    )

    assert report.executed is True
    assert report.results[0].status == "failed"
    assert "ValueError" in report.results[0].message


def test_simulated_provider_must_return_version(
    tmp_path,
    monkeypatch,
) -> None:
    outcome = InstallationOutcome(
        component_id="example",
        status="simulated",
        version=None,
        install_location="D:/Starfleet/example",
        message="Simulation completed.",
    )

    report = execute_with_stub_provider(
        tmp_path,
        monkeypatch,
        outcome,
    )

    assert report.results[0].status == "failed"
    assert "ValueError" in report.results[0].message


def test_provider_cannot_return_mismatched_component(
    tmp_path,
    monkeypatch,
) -> None:
    outcome = InstallationOutcome(
        component_id="different",
        status="installed",
        version="1.0",
        install_location="D:/Starfleet/different",
        message="Installation completed.",
    )

    report = execute_with_stub_provider(
        tmp_path,
        monkeypatch,
        outcome,
    )

    assert report.results[0].status == "failed"
    assert "ValueError" in report.results[0].message


def test_provider_cannot_report_success_with_invalid_version(
    tmp_path,
    monkeypatch,
) -> None:
    outcome = InstallationOutcome(
        component_id="example",
        status="installed",
        version="0.9",
        install_location="D:/Starfleet/example",
        message="Installation completed.",
    )

    report = execute_with_stub_provider(
        tmp_path,
        monkeypatch,
        outcome,
    )

    assert report.results[0].status == "failed"
    assert "ValueError" in report.results[0].message


def test_provider_failure_message_is_sanitized(
    tmp_path,
    monkeypatch,
) -> None:
    sensitive_message = (
        "Installer failed. "
        "Command: installer.exe --token=secret-value"
    )

    outcome = InstallationOutcome(
        component_id="example",
        status="failed",
        version=None,
        install_location=None,
        message=sensitive_message,
    )

    report = execute_with_stub_provider(
        tmp_path,
        monkeypatch,
        outcome,
    )

    result = report.results[0]

    assert result.status == "failed"
    assert result.message == (
        "Installation provider reported an unsuccessful result."
    )
    assert "secret-value" not in result.message
    assert "installer.exe" not in result.message
