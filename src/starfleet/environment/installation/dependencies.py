"""Declarative definitions of software dependencies."""

from dataclasses import dataclass

DEPENDENCY_CATEGORIES = {
    "required",
    "optional",
    "feature_specific",
    "development_only",
}


@dataclass(frozen=True)
class DependencySpec:
    """Describe a software dependency and its installation requirements."""

    component_id: str
    display_name: str
    category: str
    minimum_version: str | None = None
    estimated_download_bytes: int = 0
    estimated_install_bytes: int = 0
    selected: bool = True

    def __post_init__(self) -> None:
        """Validate dependency metadata."""

        if not self.component_id.strip():
            raise ValueError("component_id cannot be empty.")

        if not self.display_name.strip():
            raise ValueError("display_name cannot be empty.")

        if self.category not in DEPENDENCY_CATEGORIES:
            raise ValueError(f"Unsupported dependency category: {self.category}")

        if self.estimated_download_bytes < 0:
            raise ValueError("Download size cannot be negative.")

        if self.estimated_install_bytes < 0:
            raise ValueError("Installation size cannot be negative.")

        if self.minimum_version is not None:
            if not self.minimum_version.strip():
                raise ValueError("minimum_version cannot be empty.")


DEVELOPMENT_DEPENDENCIES = (
    DependencySpec(
        component_id="python",
        display_name="Python",
        category="required",
        minimum_version="3.15",
        estimated_download_bytes=0,
        estimated_install_bytes=0,
    ),
    DependencySpec(
        component_id="docker",
        display_name="Docker Desktop",
        category="development_only",
        minimum_version=None,
        estimated_download_bytes=0,
        estimated_install_bytes=0,
    ),
    DependencySpec(
        component_id="postgresql",
        display_name="PostgreSQL",
        category="required",
        minimum_version="18",
        estimated_download_bytes=0,
        estimated_install_bytes=0,
    ),
)
