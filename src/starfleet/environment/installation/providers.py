"""Installation provider interfaces and simulated provider."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from starfleet.environment.installation.artifacts import VerifiedPackage
from starfleet.environment.installation.planning import InstallationPlanItem


@dataclass(frozen=True)
class InstallationOutcome:
    """Result returned by an installation provider."""

    component_id: str
    status: str
    version: str | None
    install_location: str | None
    message: str


class InstallationProvider(ABC):
    """Common interface for software installation providers."""

    @abstractmethod
    def install(
        self,
        item: InstallationPlanItem,
        package: VerifiedPackage,
        destination: Path,
    ) -> InstallationOutcome:
        """Install one verified package."""


class SimulatedInstallationProvider(InstallationProvider):
    """Simulate an installation without changing the system."""

    def install(
        self,
        item: InstallationPlanItem,
        package: VerifiedPackage,
        destination: Path,
    ) -> InstallationOutcome:
        """Return a simulated result without executing the package."""

        return InstallationOutcome(
            component_id=item.component_id,
            status="simulated",
            version=item.minimum_version,
            install_location=str(destination / item.component_id),
            message=(
                f"Simulation only. Verified package {package.path.name}; no software was installed."
            ),
        )
