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
    assess_storage,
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
    approval_required: bool = True
    approved: bool = False

    @property
    def requires_installation(self) -> bool:
        """Return whether any dependency needs installation or upgrading."""

        return any(
            item.status
            in {
                "install_required",
                "version_incompatible",
            }
            for item in self.items
        )

    @property
    def requires_review(self) -> bool:
        """Return whether any dependency needs manual investigation."""

        return any(item.status == "review_required" for item in self.items)

    @property
    def storage_sufficient(self) -> bool:
        """Return whether the destination has sufficient free space."""

        return self.storage_assessment.sufficient_space

    @property
    def ready_for_approval(self) -> bool:
        """Return whether the plan is safe to present for approval."""

        return not self.requires_review and self.storage_sufficient


def _version_parts(version: str) -> tuple[int, ...] | None:
    """Extract a numeric version sequence for basic comparison."""

    match = re.match(r"^\s*(\d+(?:\.\d+)*)", version)

    if match is None:
        return None

    return tuple(int(part) for part in match.group(1).split("."))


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
        if detection.component_id == component_id and detection.status != "not_detected"
    ]

    if not matches:
        return None

    available_matches = [detection for detection in matches if detection.status == "available"]

    candidates = available_matches or matches

    # Prefer the highest verifiable version when multiple installations
    # of the same component are detected.
    return max(
        candidates,
        key=lambda detection: _version_parts(detection.version or "") or (-1,),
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

    detection = _find_detection(
        dependency.component_id,
        detections,
    )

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

    if detection.status != "available":
        return InstallationPlanItem(
            component_id=dependency.component_id,
            display_name=dependency.display_name,
            category=dependency.category,
            status="review_required",
            detected_version=detection.version,
            minimum_version=dependency.minimum_version,
            detected_location=(detection.install_location or detection.executable_path),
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
            detected_location=(detection.install_location or detection.executable_path),
            estimated_download_bytes=0,
            estimated_install_bytes=0,
            explanation=("The installation was detected, but its version is unknown."),
        )

    if dependency.minimum_version is None:
        return InstallationPlanItem(
            component_id=dependency.component_id,
            display_name=dependency.display_name,
            category=dependency.category,
            status="satisfied",
            detected_version=detection.version,
            minimum_version=None,
            detected_location=(detection.install_location or detection.executable_path),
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
            detected_location=(detection.install_location or detection.executable_path),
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
            detected_location=(detection.install_location or detection.executable_path),
            estimated_download_bytes=0,
            estimated_install_bytes=0,
            explanation=("The detected version meets the minimum requirement."),
        )

    return InstallationPlanItem(
        component_id=dependency.component_id,
        display_name=dependency.display_name,
        category=dependency.category,
        status="version_incompatible",
        detected_version=detection.version,
        minimum_version=dependency.minimum_version,
        detected_location=(detection.install_location or detection.executable_path),
        estimated_download_bytes=dependency.estimated_download_bytes,
        estimated_install_bytes=dependency.estimated_install_bytes,
        explanation=("The detected version is below the minimum required version."),
    )


def create_installation_plan(
    dependencies: Iterable[DependencySpec],
    detections: Iterable[SoftwareDetection],
    destination: Path,
    safety_reserve_bytes: int = DEFAULT_SAFETY_RESERVE_BYTES,
) -> InstallationPlan:
    """Create a proposed installation plan without changing the system."""

    dependency_list = tuple(dependencies)
    detection_list = tuple(detections)

    component_ids = [
        dependency.component_id for dependency in dependency_list if dependency.selected
    ]

    if len(component_ids) != len(set(component_ids)):
        raise ValueError("Selected dependencies must have unique component IDs.")

    items = tuple(_assess_dependency(dependency, detection_list) for dependency in dependency_list)

    total_download_bytes = sum(item.estimated_download_bytes for item in items)

    total_install_bytes = sum(item.estimated_install_bytes for item in items)

    # Downloads and installed files may coexist during installation.
    # Assess their combined peak storage requirement.
    required_bytes = total_download_bytes + total_install_bytes

    storage_assessment = assess_storage(
        target_path=destination,
        required_bytes=required_bytes,
        safety_reserve_bytes=safety_reserve_bytes,
    )

    return InstallationPlan(
        destination=str(destination),
        items=items,
        storage_assessment=storage_assessment,
        total_download_bytes=total_download_bytes,
        total_install_bytes=total_install_bytes,
    )
