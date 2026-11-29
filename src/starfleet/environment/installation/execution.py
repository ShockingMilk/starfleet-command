"""Controlled execution of approved installation plans."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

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
from starfleet.environment.storage.assessment import assess_storage


@dataclass(frozen=True)
class InstallationExecutionReport:
    """Results from executing an approved installation plan."""

    results: tuple[InstallationOutcome, ...]
    executed: bool


def execute_installation_plan(
    plan: InstallationPlan,
    approval: InstallationApproval,
    provider: InstallationProvider,
    artifacts: Mapping[str, PackageArtifact],
) -> InstallationExecutionReport:
    """Execute approved installation items using a provider."""

    if not validate_approval(plan, approval):
        raise PermissionError("A valid approval for this exact installation plan is required.")

    if not plan.ready_for_approval:
        raise ValueError("Installation plan is no longer ready for execution.")

    current_storage = assess_storage(
        target_path=Path(plan.destination),
        required_bytes=plan.storage_assessment.required_bytes,
        safety_reserve_bytes=plan.storage_assessment.safety_reserve_bytes,
    )

    if not current_storage.sufficient_space:
        raise OSError(
            "Available storage has fallen below the installation "
            "requirement. Create a new plan after resolving the shortage."
        )

    results: list[InstallationOutcome] = []
    destination = Path(plan.destination)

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
                raise ValueError("Package component does not match the planned dependency.")

            verified_package = verify_package(artifact)

            outcome = provider.install(
                item=item,
                package=verified_package,
                destination=destination,
            )

            if outcome.component_id != item.component_id:
                raise ValueError("Installation provider returned an unexpected component.")

            results.append(outcome)

        except Exception as error:
            results.append(
                InstallationOutcome(
                    component_id=item.component_id,
                    status="failed",
                    version=None,
                    install_location=None,
                    message=str(error),
                )
            )

    return InstallationExecutionReport(
        results=tuple(results),
        executed=True,
    )
