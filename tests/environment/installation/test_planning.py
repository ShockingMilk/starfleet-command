"""Tests for installation planning and preflight checks."""

from collections import namedtuple
from pathlib import Path

import pytest

from starfleet.environment.discovery.models import SoftwareDetection
from starfleet.environment.installation.dependencies import DependencySpec
from starfleet.environment.installation.planning import (
    create_installation_plan,
)

DiskUsage = namedtuple("DiskUsage", ("total", "used", "free"))


def create_detection(
    component_id: str = "python",
    status: str = "available",
    version: str | None = "3.15.2",
    executable_path: str = "D:/Python/python.exe",
    install_location: str = "D:/Python",
) -> SoftwareDetection:
    """Create a sample software discovery result."""

    return SoftwareDetection(
        component_id=component_id,
        display_name=component_id.title(),
        status=status,
        version=version,
        executable_path=executable_path,
        install_location=install_location,
        detection_source="test",
        details=None,
    )


def create_dependency(
    component_id: str = "python",
    minimum_version: str | None = "3.15",
    download_bytes: int = 100,
    install_bytes: int = 200,
    selected: bool = True,
) -> DependencySpec:
    """Create a sample dependency specification."""

    return DependencySpec(
        component_id=component_id,
        display_name=component_id.title(),
        category="required",
        minimum_version=minimum_version,
        estimated_download_bytes=download_bytes,
        estimated_install_bytes=install_bytes,
        selected=selected,
    )


def mock_disk_usage(monkeypatch, free_bytes: int = 10_000):
    """Provide predictable disk capacity for planning tests."""

    monkeypatch.setattr(
        "starfleet.environment.storage.assessment.shutil.disk_usage",
        lambda path: DiskUsage(
            20_000,
            20_000 - free_bytes,
            free_bytes,
        ),
    )


def test_compatible_installation_is_satisfied(
    tmp_path,
    monkeypatch,
) -> None:
    mock_disk_usage(monkeypatch)

    plan = create_installation_plan(
        dependencies=(create_dependency(),),
        detections=(create_detection(),),
        destination=tmp_path,
        safety_reserve_bytes=100,
    )

    assert plan.items[0].status == "satisfied"
    assert plan.requires_installation is False
    assert plan.ready_for_approval is True


def test_missing_software_requires_installation(
    tmp_path,
    monkeypatch,
) -> None:
    mock_disk_usage(monkeypatch)

    plan = create_installation_plan(
        dependencies=(create_dependency(),),
        detections=(),
        destination=tmp_path,
        safety_reserve_bytes=100,
    )

    item = plan.items[0]

    assert item.status == "install_required"
    assert item.estimated_download_bytes == 100
    assert item.estimated_install_bytes == 200
    assert plan.requires_installation is True


def test_old_version_is_marked_incompatible(
    tmp_path,
    monkeypatch,
) -> None:
    mock_disk_usage(monkeypatch)

    plan = create_installation_plan(
        dependencies=(create_dependency(minimum_version="3.15"),),
        detections=(create_detection(version="3.14.9"),),
        destination=tmp_path,
        safety_reserve_bytes=100,
    )

    assert plan.items[0].status == "version_incompatible"
    assert plan.requires_installation is True


def test_unknown_version_requires_review(
    tmp_path,
    monkeypatch,
) -> None:
    mock_disk_usage(monkeypatch)

    plan = create_installation_plan(
        dependencies=(create_dependency(),),
        detections=(create_detection(version=None),),
        destination=tmp_path,
        safety_reserve_bytes=100,
    )

    assert plan.items[0].status == "review_required"
    assert plan.requires_review is True
    assert plan.ready_for_approval is False


def test_unavailable_installation_requires_review(
    tmp_path,
    monkeypatch,
) -> None:
    mock_disk_usage(monkeypatch)

    plan = create_installation_plan(
        dependencies=(create_dependency(),),
        detections=(create_detection(status="installed_unavailable"),),
        destination=tmp_path,
        safety_reserve_bytes=100,
    )

    assert plan.items[0].status == "review_required"
    assert plan.requires_review is True


def test_unselected_dependency_is_not_planned(
    tmp_path,
    monkeypatch,
) -> None:
    mock_disk_usage(monkeypatch)

    plan = create_installation_plan(
        dependencies=(create_dependency(selected=False),),
        detections=(),
        destination=tmp_path,
        safety_reserve_bytes=100,
    )

    assert plan.items[0].status == "not_selected"
    assert plan.requires_installation is False
    assert plan.total_download_bytes == 0
    assert plan.total_install_bytes == 0


def test_storage_assessment_includes_download_and_install_sizes(
    tmp_path,
    monkeypatch,
) -> None:
    mock_disk_usage(monkeypatch, free_bytes=1000)

    plan = create_installation_plan(
        dependencies=(
            create_dependency(
                download_bytes=300,
                install_bytes=400,
            ),
        ),
        detections=(),
        destination=tmp_path,
        safety_reserve_bytes=100,
    )

    assert plan.storage_assessment.required_bytes == 700
    assert plan.storage_sufficient is True


def test_insufficient_storage_prevents_approval(
    tmp_path,
    monkeypatch,
) -> None:
    mock_disk_usage(monkeypatch, free_bytes=500)

    plan = create_installation_plan(
        dependencies=(
            create_dependency(
                download_bytes=300,
                install_bytes=400,
            ),
        ),
        detections=(),
        destination=tmp_path,
        safety_reserve_bytes=100,
    )

    assert plan.storage_sufficient is False
    assert plan.ready_for_approval is False


def test_plan_requires_approval_and_is_not_approved(
    tmp_path,
    monkeypatch,
) -> None:
    mock_disk_usage(monkeypatch)

    plan = create_installation_plan(
        dependencies=(create_dependency(),),
        detections=(),
        destination=tmp_path,
        safety_reserve_bytes=100,
    )

    assert plan.approval_required is True
    assert plan.approved is False


def test_duplicate_selected_dependencies_are_rejected(
    tmp_path,
    monkeypatch,
) -> None:
    mock_disk_usage(monkeypatch)

    with pytest.raises(ValueError, match="unique component IDs"):
        create_installation_plan(
            dependencies=(
                create_dependency(),
                create_dependency(),
            ),
            detections=(),
            destination=tmp_path,
            safety_reserve_bytes=100,
        )


@pytest.mark.parametrize(
    "version,minimum,expected",
    [
        ("3.15.2", "3.15", "satisfied"),
        ("18.1", "18", "satisfied"),
        ("3.14.9", "3.15", "version_incompatible"),
    ],
)
def test_numeric_version_comparisons(
    tmp_path,
    monkeypatch,
    version: str,
    minimum: str,
    expected: str,
) -> None:
    mock_disk_usage(monkeypatch)

    plan = create_installation_plan(
        dependencies=(create_dependency(minimum_version=minimum),),
        detections=(create_detection(version=version),),
        destination=tmp_path,
        safety_reserve_bytes=100,
    )

    assert plan.items[0].status == expected


def test_unparseable_version_requires_review(
    tmp_path,
    monkeypatch,
) -> None:
    mock_disk_usage(monkeypatch)

    plan = create_installation_plan(
        dependencies=(create_dependency(),),
        detections=(create_detection(version="custom-build"),),
        destination=tmp_path,
        safety_reserve_bytes=100,
    )

    assert plan.items[0].status == "review_required"
    assert plan.ready_for_approval is False



def test_plan_exposes_combined_storage_assessment_for_shared_filesystem(
    tmp_path,
    monkeypatch,
):
    mock_disk_usage(monkeypatch, free_bytes=10_000)

    installation = tmp_path / "application"
    packages = tmp_path / "packages"

    plan = create_installation_plan(
        dependencies=(
            create_dependency(
                download_bytes=300,
                install_bytes=400,
            ),
        ),
        detections=(),
        destination=installation,
        package_directory=packages,
        safety_reserve_bytes=100,
    )

    assert plan.storage_assessment is plan.download_storage_assessment
    assert plan.storage_assessment.required_bytes == 700
    assert str(packages.resolve()) in plan.storage_assessment.additional_paths
    assert plan.storage_sufficient


def test_plan_uses_separate_assessments_for_separate_filesystems(
    tmp_path,
    monkeypatch,
):
    mock_disk_usage(monkeypatch, free_bytes=10_000)

    installation = tmp_path / "application"
    packages = tmp_path / "packages"
    installation.mkdir()
    packages.mkdir()

    import os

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

    plan = create_installation_plan(
        dependencies=(
            create_dependency(
                download_bytes=300,
                install_bytes=400,
            ),
        ),
        detections=(),
        destination=installation,
        package_directory=packages,
        safety_reserve_bytes=100,
    )

    assert plan.storage_assessment is not plan.download_storage_assessment
    assert plan.storage_assessment.required_bytes == 400
    assert plan.download_storage_assessment.required_bytes == 300
    assert plan.storage_sufficient
