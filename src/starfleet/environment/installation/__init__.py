"""Installation inventory, planning, and execution management."""

from starfleet.environment.installation.approval import (
    APPROVAL_PHRASE,
    InstallationApproval,
    approve_installation_plan,
    fingerprint_plan,
    validate_approval,
)
from starfleet.environment.installation.artifacts import (
    PackageArtifact,
    VerifiedPackage,
    verify_package,
)
from starfleet.environment.installation.dependencies import (
    DEPENDENCY_CATEGORIES,
    DEVELOPMENT_DEPENDENCIES,
    DependencySpec,
)
from starfleet.environment.installation.download_history import (
    load_download_history,
    save_download_record,
)
from starfleet.environment.installation.downloads import (
    DownloadRecord,
    DownloadResult,
    DownloadSpec,
    download_package,
    validate_download_spec,
)
from starfleet.environment.installation.execution import (
    InstallationExecutionReport,
    execute_installation_plan,
)
from starfleet.environment.installation.manager import (
    create_installation_id,
    discover_and_refresh_manifest,
    record_installation_outcomes,
    refresh_installation_manifest,
    synchronize_discoveries,
)
from starfleet.environment.installation.manifest import (
    InstallationManifest,
    InstallationRecord,
    load_manifest,
    save_manifest,
    update_installation,
)
from starfleet.environment.installation.planning import (
    InstallationPlan,
    InstallationPlanItem,
    create_installation_plan,
)
from starfleet.environment.installation.providers import (
    InstallationOutcome,
    InstallationProvider,
    SimulatedInstallationProvider,
)

__all__ = [
    "APPROVAL_PHRASE",
    "DEVELOPMENT_DEPENDENCIES",
    "DEPENDENCY_CATEGORIES",
    "DependencySpec",
    "InstallationApproval",
    "InstallationExecutionReport",
    "InstallationManifest",
    "InstallationOutcome",
    "InstallationPlan",
    "InstallationPlanItem",
    "InstallationProvider",
    "InstallationRecord",
    "PackageArtifact",
    "SimulatedInstallationProvider",
    "VerifiedPackage",
    "approve_installation_plan",
    "create_installation_id",
    "create_installation_plan",
    "discover_and_refresh_manifest",
    "execute_installation_plan",
    "fingerprint_plan",
    "load_manifest",
    "record_installation_outcomes",
    "refresh_installation_manifest",
    "save_manifest",
    "synchronize_discoveries",
    "update_installation",
    "validate_approval",
    "verify_package",
    "DownloadRecord",
    "DownloadResult",
    "DownloadSpec",
    "download_package",
    "load_download_history",
    "save_download_record",
    "validate_download_spec",
]
