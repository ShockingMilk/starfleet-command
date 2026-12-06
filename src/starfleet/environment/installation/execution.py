"""Controlled execution of approved installation plans."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from starfleet.environment.installation.approval import (
    InstallationApproval,
    validate_approval,
)
from starfleet.environment.installation.artifacts import (
    PackageArtifact,
    verify_package,
)
from starfleet.environment.installation.planning import InstallationPlan
from starfleet.environment.installation.providers import (
    InstallationOutcome,
    InstallationProvider,
)
from starfleet.environment.installation.versioning import (
    version_satisfies_minimum,
)
from starfleet.environment.storage.assessment import assess_storage


@dataclass(frozen=True)
class InstallationExecutionReport:
    """Results from executing an approved installation plan."""

    results: tuple[InstallationOutcome, ...]
    executed: bool


def _validate_provider_outcome(
    outcome: InstallationOutcome,
    component_id: str,
    minimum_version: str,
) -> None:
    """Validate a provider result against the requested installation."""

    if not isinstance(outcome, InstallationOutcome):
        raise TypeError(
            "Installation provider returned an invalid outcome."
        )

    if outcome.component_id != component_id:
        raise ValueError(
            "Installation provider returned an unexpected component."
        )

    # Providers may report only outcomes that make sense for an
    # installation operation. The execution workflow owns the other states.
    if outcome.status not in {"installed", "simulated", "failed"}:
        raise ValueError(
            "Installation provider returned an unsupported outcome status."
        )

    if outcome.status == "failed":
        return

    if outcome.version is None:
        raise ValueError(
            "Provider outcome did not include a version."
        )

    if outcome.install_location is None:
        raise ValueError(
            "Provider outcome did not include an installation location."
        )

    if not version_satisfies_minimum(
        outcome.version,
        minimum_version,
    ):
        raise ValueError(
            "Provider outcome does not satisfy the required minimum version."
        )


def _provider_failure_outcome(component_id: str) -> InstallationOutcome:
    """Return a sanitized failure result for a provider-reported failure."""

    return InstallationOutcome(
        component_id=component_id,
        status="failed",
        version=None,
        install_location=None,
        message="Installation provider reported an unsuccessful result.",
    )


def execute_installation_plan(
    plan: InstallationPlan,
    approval: InstallationApproval,
    provider: InstallationProvider,
    artifacts: Mapping[str, PackageArtifact],
    *,
    approval_context: dict[str, Any] | None = None,
) -> InstallationExecutionReport:
    """Execute approved installation items using a provider."""

    if not validate_approval(plan, approval, approval_context):
        raise PermissionError(
            "A valid approval for this exact installation plan and context "
            "is required."
        )

    if not plan.ready_for_approval:
        raise ValueError(
            "Installation plan is no longer ready for execution."
        )

    current_storage = assess_storage(
        target_path=Path(plan.destination),
        required_bytes=plan.storage_assessment.required_bytes,
        safety_reserve_bytes=plan.storage_assessment.safety_reserve_bytes,
    )

    if not current_storage.sufficient_space:
        raise OSError(
            "Available storage has fallen below the installation requirement. "
            "Create a new plan after resolving the shortage."
        )

    results: list[InstallationOutcome] = []
    destination = Path(plan.destination)
    provider_called = False

    for item in plan.items:
        if item.status == "not_selected":
            results.append(
                InstallationOutcome(
                    component_id=item.component_id,
                    status="not_selected",
                    version=None,
                    install_location=None,
                    message="Dependency was not selected.",
                )
            )
            continue

        if item.status == "satisfied":
            results.append(
                InstallationOutcome(
                    component_id=item.component_id,
                    status="already_satisfied",
                    version=item.detected_version,
                    install_location=item.detected_location,
                    message="A compatible installation already exists.",
                )
            )
            continue

        if item.status == "review_required":
            results.append(
                InstallationOutcome(
                    component_id=item.component_id,
                    status="failed",
                    version=None,
                    install_location=None,
                    message="Dependency requires manual review.",
                )
            )
            continue

        if (
            item.status == "version_incompatible"
            and not plan.upgrades_allowed
        ):
            results.append(
                InstallationOutcome(
                    component_id=item.component_id,
                    status="failed",
                    version=None,
                    install_location=None,
                    message="Upgrade was not explicitly authorized.",
                )
            )
            continue

        if item.status not in {
            "install_required",
            "version_incompatible",
        }:
            results.append(
                InstallationOutcome(
                    component_id=item.component_id,
                    status="failed",
                    version=None,
                    install_location=None,
                    message="Unsupported installation plan status.",
                )
            )
            continue

        artifact = artifacts.get(item.component_id)

        if artifact is None:
            results.append(
                InstallationOutcome(
                    component_id=item.component_id,
                    status="failed",
                    version=None,
                    install_location=None,
                    message="No installation package was supplied.",
                )
            )
            continue

        try:
            if artifact.component_id != item.component_id:
                raise ValueError(
                    "Package component does not match the planned dependency."
                )

            verified_package = verify_package(artifact)

            provider_called = True

            outcome = provider.install(
                item=item,
                package=verified_package,
                destination=destination,
            )

            _validate_provider_outcome(
                outcome,
                item.component_id,
                item.minimum_version,
            )

            if outcome.status == "failed":
                results.append(
                    _provider_failure_outcome(item.component_id)
                )
            else:
                results.append(outcome)

        except Exception as error:
            results.append(
                InstallationOutcome(
                    component_id=item.component_id,
                    status="failed",
                    version=None,
                    install_location=None,
                    message=(
                        f"Installation operation failed "
                        f"({type(error).__name__})."
                    ),
                )
            )

    return InstallationExecutionReport(
        results=tuple(results),
        executed=provider_called,
    )
