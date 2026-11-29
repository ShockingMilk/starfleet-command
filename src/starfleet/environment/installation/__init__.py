"""Installation inventory, planning, and manifest management."""

from starfleet.environment.installation.dependencies import (
    DEPENDENCY_CATEGORIES,
    DEVELOPMENT_DEPENDENCIES,
    DependencySpec,
)
from starfleet.environment.installation.manager import (
    create_installation_id,
    discover_and_refresh_manifest,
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

__all__ = [
    "DEVELOPMENT_DEPENDENCIES",
    "DEPENDENCY_CATEGORIES",
    "DependencySpec",
    "InstallationManifest",
    "InstallationPlan",
    "InstallationPlanItem",
    "InstallationRecord",
    "create_installation_id",
    "create_installation_plan",
    "discover_and_refresh_manifest",
    "load_manifest",
    "refresh_installation_manifest",
    "save_manifest",
    "synchronize_discoveries",
    "update_installation",
]
