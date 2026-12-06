"""Installation provider interfaces and simulated provider."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from starfleet.environment.installation.artifacts import VerifiedPackage
from starfleet.environment.installation.planning import InstallationPlanItem


@dataclass(frozen=True)
class InstallationOutcome:
    """Result returned by an installation provider or execution workflow."""

    component_id: str
    status: str
    version: str | None
    install_location: str | None
    message: str

    def __post_init__(self) -> None:
        """Reject incomplete or malformed outcome data."""

        if (
            not isinstance(self.component_id, str)
            or not self.component_id.strip()
        ):
            raise ValueError(
                "Installation outcome component_id cannot be empty."
            )

        if not isinstance(self.status, str):
            raise TypeError("Installation outcome status must be a string.")

        allowed_statuses = {
            "installed",
            "simulated",
            "failed",
            "not_selected",
            "already_satisfied",
        }

        if self.status not in allowed_statuses:
            raise ValueError(
                "Installation outcome status is not supported."
            )

        if self.version is not None:
            if (
                not isinstance(self.version, str)
                or not self.version.strip()
            ):
                raise ValueError(
                    "Installation outcome version must be non-empty or None."
                )

        if self.install_location is not None:
            if (
                not isinstance(self.install_location, str)
                or not self.install_location.strip()
            ):
                raise ValueError(
                    "Installation outcome location must be non-empty or None."
                )

        if (
            not isinstance(self.message, str)
            or not self.message.strip()
        ):
            raise ValueError(
                "Installation outcome message cannot be empty."
            )


class InstallationProvider(ABC):
    """Common interface for software installation providers."""

    def approval_identity(self) -> str:
        """Return stable identity for approval fingerprinting.

        Configurable providers must override this method and include all
        configuration that can change installation behavior.
        """

        provider_type = type(self)
        return (
            f"{provider_type.__module__}."
            f"{provider_type.__qualname__}"
        )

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
                f"Simulation only. Verified package {package.path.name}; "
                "no software was installed."
            ),
        )
