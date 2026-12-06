"""Explicit approval for installation plans and execution context."""

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from starfleet.environment.installation.planning import InstallationPlan

APPROVAL_PHRASE = "APPROVE INSTALLATION"


@dataclass(frozen=True)
class InstallationApproval:
    """Approval for one specific installation plan and execution context."""

    plan_fingerprint: str
    approved: bool


def fingerprint_plan(
    plan: InstallationPlan,
    context: dict[str, Any] | None = None,
) -> str:
    """Create a deterministic fingerprint for a plan and optional context."""

    plan_data = {
        "destination": plan.destination,
        "items": [
            {
                "component_id": item.component_id,
                "display_name": item.display_name,
                "category": item.category,
                "status": item.status,
                "detected_version": item.detected_version,
                "minimum_version": item.minimum_version,
                "detected_location": item.detected_location,
                "download_bytes": item.estimated_download_bytes,
                "install_bytes": item.estimated_install_bytes,
                "explanation": item.explanation,
            }
            for item in plan.items
        ],
        "total_download_bytes": plan.total_download_bytes,
        "total_install_bytes": plan.total_install_bytes,
        "required_bytes": plan.storage_assessment.required_bytes,
        "reserve_bytes": plan.storage_assessment.safety_reserve_bytes,
        "upgrades_allowed": plan.upgrades_allowed,
        "context": context or {},
    }

    try:
        serialized = json.dumps(
            plan_data,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        )
    except (TypeError, ValueError) as error:
        raise ValueError("Approval context must contain JSON-compatible values.") from error

    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def approve_installation_plan(
    plan: InstallationPlan,
    confirmation: str,
    context: dict[str, Any] | None = None,
) -> InstallationApproval:
    """Create an approval after explicit confirmation."""

    if confirmation != APPROVAL_PHRASE:
        raise ValueError("Installation approval confirmation did not match.")

    if not plan.ready_for_approval:
        if plan.requires_upgrade and not plan.upgrades_allowed:
            raise ValueError(
                "This plan contains an upgrade. Explicitly enable upgrades "
                "before approval."
            )
        raise ValueError("This installation plan is not ready for approval.")

    if not plan.requires_installation:
        raise ValueError("The plan does not require an installation.")

    return InstallationApproval(
        plan_fingerprint=fingerprint_plan(plan, context),
        approved=True,
    )


def validate_approval(
    plan: InstallationPlan,
    approval: InstallationApproval,
    context: dict[str, Any] | None = None,
) -> bool:
    """Verify that approval belongs to the current plan and context."""

    if not isinstance(approval, InstallationApproval):
        return False

    if approval.approved is not True:
        return False

    try:
        expected_fingerprint = fingerprint_plan(plan, context)
    except (TypeError, ValueError):
        return False

    return approval.plan_fingerprint == expected_fingerprint
