"""Installation planning and preflight safety checks."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from starfleet.environment.discovery.models import SoftwareDetection
from starfleet.environment.installation.dependencies import DependencySpec
from starfleet.environment.storage.assessment import (
    DEFAULT_SAFETY_RESERVE_BYTES,
    StorageAssessment,
    assess_storage_requirements,
)

PLAN_STATUSES = {
    "satisfied",
    "install_required",
    "version_incompatible",
    "review_required",
    "not_selected",
}


@dataclass(frozen=True)
class InstallationPlanItem:
    """Assessment of one requested software dependency."""

    component_id: str
    display_name: str
    category: str
    status: str
    detected_version: str | None
    minimum_version: str | None
    detected_location: str | None
    estimated_download_bytes: int
    estimated_install_bytes: int
    explanation: str


@dataclass(frozen=True)
class InstallationPlan:
    """Complete proposed installation plan."""

    destination: str
    items: tuple[InstallationPlanItem, ...]
    storage_assessment: StorageAssessment
    total_download_bytes: int
    total_install_bytes: int
    download_storage_assessment: StorageAssessment | None = None
    approval_required: bool = True
    approved: bool = False
    upgrades_allowed: bool = False

    @property
    def requires_upgrade(self) -> bool:
        """Return whether an existing installation is below the required version."""

        return any(item.status == "version_incompatible" for item in self.items)

    @property
    def requires_installation(self) -> bool:
        """Return whether any dependency needs installation or upgrading."""

        return any(
            item.status in {"install_required", "version_incompatible"}
            for item in self.items
        )

    @property
    def requires_review(self) -> bool:
        """Return whether any dependency needs manual investigation."""

        return any(item.status == "review_required" for item in self.items)

    @property
    def storage_sufficient(self) -> bool:
        """Return whether all required filesystems have sufficient free space."""

        return (
            self.storage_assessment.sufficient_space
            and (
                self.download_storage_assessment is None
                or self.download_storage_assessment.sufficient_space
            )
        )

    @property
    def ready_for_approval(self) -> bool:
        """Return whether the plan is safe to present for approval."""

        return (
            not self.requires_review
            and self.storage_sufficient
            and (not self.requires_upgrade or self.upgrades_allowed)
        )


def _version_parts(version: str) -> tuple[int, ...] | None:
    """Parse a strictly numeric version for conservative comparison."""

    if not isinstance(version, str):
        return None

    normalized = version.strip()

    if not re.fullmatch(r"\d+(?:\.\d+)*", normalized):
        return None

    try:
        return tuple(int(part) for part in normalized.split("."))
    except ValueError:
        return None


def _version_meets_minimum(
    detected_version: str,
    minimum_version: str,
) -> bool | None:
    """Compare numeric versions, returning None when comparison is unsafe."""

    detected = _version_parts(detected_version)
    minimum = _version_parts(minimum_version)

    if detected is None or minimum is None:
        return None

    length = max(len(detected), len(minimum))
    detected += (0,) * (length - len(detected))
    minimum += (0,) * (length - len(minimum))

    return detected >= minimum


def _find_detection(
    component_id: str,
    detections: tuple[SoftwareDetection, ...],
) -> SoftwareDetection | None:
    """Find an available or potentially installed matching component."""

    matches = [
        detection
        for detection in detections
        if detection.component_id == component_id
        and detection.status != "not_detected"
    ]

    if not matches:
        return None

    available_matches = [
        detection for detection in matches if detection.status == "available"
    ]
    candidates = available_matches or matches

    return max(
        candidates,
        key=lambda detection: (
            _version_parts(detection.version or "") or (-1,)
        ),
    )


def _assess_dependency(
    dependency: DependencySpec,
    detections: tuple[SoftwareDetection, ...],
) -> InstallationPlanItem:
    """Assess one dependency against discovered software."""

    if not dependency.selected:
        return InstallationPlanItem(
            component_id=dependency.component_id,
            display_name=dependency.display_name,
            category=dependency.category,
            status="not_selected",
            detected_version=None,
            minimum_version=dependency.minimum_version,
            detected_location=None,
            estimated_download_bytes=0,
            estimated_install_bytes=0,
            explanation="This dependency was not selected.",
        )

    detection = _find_detection(dependency.component_id, detections)

    if detection is None:
        return InstallationPlanItem(
            component_id=dependency.component_id,
            display_name=dependency.display_name,
            category=dependency.category,
            status="install_required",
            detected_version=None,
            minimum_version=dependency.minimum_version,
            detected_location=None,
            estimated_download_bytes=dependency.estimated_download_bytes,
            estimated_install_bytes=dependency.estimated_install_bytes,
            explanation="No compatible installation was detected.",
        )

    detected_location = detection.install_location or detection.executable_path

    if detection.status != "available":
        return InstallationPlanItem(
            component_id=dependency.component_id,
            display_name=dependency.display_name,
            category=dependency.category,
            status="review_required",
            detected_version=detection.version,
            minimum_version=dependency.minimum_version,
            detected_location=detected_location,
            estimated_download_bytes=0,
            estimated_install_bytes=0,
            explanation=(
                "Software appears to be installed, but its executable "
                "or availability could not be verified."
            ),
        )

    if not detection.version:
        return InstallationPlanItem(
            component_id=dependency.component_id,
            display_name=dependency.display_name,
            category=dependency.category,
            status="review_required",
            detected_version=None,
            minimum_version=dependency.minimum_version,
            detected_location=detected_location,
            estimated_download_bytes=0,
            estimated_install_bytes=0,
            explanation="The installation was detected, but its version is unknown.",
        )

    if dependency.minimum_version is None:
        return InstallationPlanItem(
            component_id=dependency.component_id,
            display_name=dependency.display_name,
            category=dependency.category,
            status="satisfied",
            detected_version=detection.version,
            minimum_version=None,
            detected_location=detected_location,
            estimated_download_bytes=0,
            estimated_install_bytes=0,
            explanation="An available installation was detected.",
        )

    comparison = _version_meets_minimum(
        detection.version,
        dependency.minimum_version,
    )

    if comparison is None:
        return InstallationPlanItem(
            component_id=dependency.component_id,
            display_name=dependency.display_name,
            category=dependency.category,
            status="review_required",
            detected_version=detection.version,
            minimum_version=dependency.minimum_version,
            detected_location=detected_location,
            estimated_download_bytes=0,
            estimated_install_bytes=0,
            explanation=(
                "The detected version could not be safely compared "
                "with the minimum required version."
            ),
        )

    if comparison:
        return InstallationPlanItem(
            component_id=dependency.component_id,
            display_name=dependency.display_name,
            category=dependency.category,
            status="satisfied",
            detected_version=detection.version,
            minimum_version=dependency.minimum_version,
            detected_location=detected_location,
            estimated_download_bytes=0,
            estimated_install_bytes=0,
            explanation="The detected version meets the minimum requirement.",
        )

    return InstallationPlanItem(
        component_id=dependency.component_id,
        display_name=dependency.display_name,
        category=dependency.category,
        status="version_incompatible",
        detected_version=detection.version,
        minimum_version=dependency.minimum_version,
        detected_location=detected_location,
        estimated_download_bytes=dependency.estimated_download_bytes,
        estimated_install_bytes=dependency.estimated_install_bytes,
        explanation="The detected version is below the minimum required version.",
    )


def create_installation_plan(
    dependencies: Iterable[DependencySpec],
    detections: Iterable[SoftwareDetection],
    destination: Path,
    safety_reserve_bytes: int = DEFAULT_SAFETY_RESERVE_BYTES,
    *,
    package_directory: Path | None = None,
    allow_upgrades: bool = False,
) -> InstallationPlan:
    """Create a proposed installation plan without changing the system.

    Installation and download storage are assessed independently. If both
    destinations are on the same filesystem, their requirements are combined.
    """

    if not isinstance(allow_upgrades, bool):
        raise TypeError("allow_upgrades must be a boolean.")

    if not isinstance(destination, Path):
        raise TypeError("Installation destination must be a Path.")

    if package_directory is None:
        package_directory = destination

    if not isinstance(package_directory, Path):
        raise TypeError("Package directory must be a Path.")

    dependency_list = tuple(dependencies)
    detection_list = tuple(detections)

    component_ids = [
        dependency.component_id
        for dependency in dependency_list
        if dependency.selected
    ]

    if len(component_ids) != len(set(component_ids)):
        raise ValueError("Selected dependencies must have unique component IDs.")

    items = tuple(
        _assess_dependency(dependency, detection_list)
        for dependency in dependency_list
    )

    total_download_bytes = sum(item.estimated_download_bytes for item in items)
    total_install_bytes = sum(item.estimated_install_bytes for item in items)

    storage_requirements = [
        (destination, total_install_bytes, "installation"),
    ]

    if total_download_bytes > 0:
        storage_requirements.append(
            (package_directory, total_download_bytes, "download")
        )

    assessments = assess_storage_requirements(
        requirements=storage_requirements,
        safety_reserve_bytes=safety_reserve_bytes,
    )

    return InstallationPlan(
        destination=str(destination.expanduser().resolve(strict=False)),
        items=items,
        storage_assessment=assessments["installation"],
        total_download_bytes=total_download_bytes,
        total_install_bytes=total_install_bytes,
        download_storage_assessment=assessments.get("download"),
        upgrades_allowed=allow_upgrades,
    )
