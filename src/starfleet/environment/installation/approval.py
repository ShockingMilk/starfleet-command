"""Explicit approval for installation plans."""

import hashlib
import json
from dataclasses import dataclass

from starfleet.environment.installation.planning import InstallationPlan

APPROVAL_PHRASE = "APPROVE INSTALLATION"


@dataclass(frozen=True)
class InstallationApproval:
    """Approval for one specific installation plan."""

    plan_fingerprint: str
    approved: bool


def fingerprint_plan(plan: InstallationPlan) -> str:
    """Create a deterministic fingerprint for an installation plan."""

    plan_data = {
        "destination": plan.destination,
        "items": [
            {
                "component_id": item.component_id,
                "status": item.status,
                "detected_version": item.detected_version,
                "minimum_version": item.minimum_version,
                "download_bytes": item.estimated_download_bytes,
                "install_bytes": item.estimated_install_bytes,
            }
            for item in plan.items
        ],
        "required_bytes": plan.storage_assessment.required_bytes,
        "reserve_bytes": plan.storage_assessment.safety_reserve_bytes,
    }

    serialized = json.dumps(
        plan_data,
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def approve_installation_plan(
    plan: InstallationPlan,
    confirmation: str,
) -> InstallationApproval:
    """Create an approval after an explicit confirmation."""

    if confirmation != APPROVAL_PHRASE:
        raise ValueError("Installation approval confirmation did not match.")

    if not plan.ready_for_approval:
        raise ValueError("This installation plan is not ready for approval.")

    if not plan.requires_installation:
        raise ValueError("The plan does not require an installation.")

    return InstallationApproval(
        plan_fingerprint=fingerprint_plan(plan),
        approved=True,
    )


def validate_approval(
    plan: InstallationPlan,
    approval: InstallationApproval,
) -> bool:
    """Verify that approval belongs to the current installation plan."""

    return approval.approved and approval.plan_fingerprint == fingerprint_plan(plan)
