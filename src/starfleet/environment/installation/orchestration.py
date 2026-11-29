"""Unified dependency setup orchestration."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from starfleet.environment.installation.approval import (
    InstallationApproval,
    approve_installation_plan,
)
from starfleet.environment.installation.artifacts import PackageArtifact
from starfleet.environment.installation.dependencies import DependencySpec
from starfleet.environment.installation.download_history import (
    save_download_record,
)
from starfleet.environment.installation.downloads import (
    DownloadRecord,
    DownloadSpec,
    download_package,
)
from starfleet.environment.installation.execution import (
    InstallationExecutionReport,
    execute_installation_plan,
)
from starfleet.environment.installation.manager import (
    record_installation_outcomes,
)
from starfleet.environment.installation.manifest import InstallationManifest
from starfleet.environment.installation.planning import (
    InstallationPlan,
    create_installation_plan,
)
from starfleet.environment.installation.providers import (
    InstallationOutcome,
    InstallationProvider,
)


@dataclass(frozen=True)
class SetupReport:
    """Summary of a complete dependency setup attempt."""

    status: str
    plan: InstallationPlan
    downloads: tuple[DownloadRecord, ...]
    execution: InstallationExecutionReport | None
    manifest: InstallationManifest
    manifest_save_requested: bool
    message: str

    @property
    def successful_installations(self) -> tuple[InstallationOutcome, ...]:
        """Return installations verified as successful."""

        if self.execution is None:
            return ()

        return tuple(result for result in self.execution.results if result.status == "installed")

    @property
    def failed_installations(self) -> tuple[InstallationOutcome, ...]:
        """Return installation operations that failed."""

        if self.execution is None:
            return ()

        return tuple(result for result in self.execution.results if result.status == "failed")

    @property
    def failed_downloads(self) -> tuple[DownloadRecord, ...]:
        """Return package downloads that failed."""

        return tuple(record for record in self.downloads if record.status == "failed")

    @property
    def completed_successfully(self) -> bool:
        """Return whether all requested operations succeeded."""

        return (
            self.status in {"already_configured", "completed"}
            and not self.failed_downloads
            and not self.failed_installations
        )


class ProviderRouter(InstallationProvider):
    """Route each installation to its configured provider."""

    def __init__(
        self,
        providers: Mapping[str, InstallationProvider],
    ) -> None:
        self.providers = dict(providers)

    def install(
        self,
        item,
        package,
        destination: Path,
    ) -> InstallationOutcome:
        """Dispatch an installation to its component provider."""

        provider = self.providers.get(item.component_id)

        if provider is None:
            raise LookupError(f"No installation provider configured for {item.component_id}.")

        return provider.install(
            item=item,
            package=package,
            destination=destination,
        )


def _failed_download_record(
    spec: DownloadSpec,
    error: Exception,
) -> DownloadRecord:
    """Create a safe failure record without retaining the full URL."""

    parsed = urlsplit(spec.url)

    return DownloadRecord(
        component_id=spec.component_id,
        status="failed",
        source_host=(parsed.hostname or "unknown").casefold(),
        filename=spec.filename,
        path=None,
        sha256=None,
        size_bytes=None,
        message=str(error),
    )


def run_setup(
    *,
    dependencies: Sequence[DependencySpec],
    detections,
    destination: Path,
    package_directory: Path,
    allowed_hosts: set[str] | frozenset[str],
    package_specs: Mapping[str, DownloadSpec],
    providers: Mapping[str, InstallationProvider],
    manifest: InstallationManifest,
    approval_confirmation: str | None = None,
    safety_reserve_bytes: int = 0,
    history_path: Path | None = None,
    save_manifest_callback: Callable[[InstallationManifest, Path], None] | None = None,
    manifest_path: Path | None = None,
    download_service: Callable = download_package,
) -> SetupReport:
    """Plan, approve, download, install, and record dependencies."""

    plan = create_installation_plan(
        dependencies=dependencies,
        detections=detections,
        destination=destination,
        safety_reserve_bytes=safety_reserve_bytes,
    )

    if not plan.ready_for_approval:
        return SetupReport(
            status="blocked",
            plan=plan,
            downloads=(),
            execution=None,
            manifest=manifest,
            manifest_save_requested=False,
            message=(
                "Setup is blocked because the plan requires review "
                "or available storage is insufficient."
            ),
        )

    installation_items = tuple(item for item in plan.items if item.status == "install_required")

    if not installation_items:
        return SetupReport(
            status="already_configured",
            plan=plan,
            downloads=(),
            execution=None,
            manifest=manifest,
            manifest_save_requested=False,
            message="All selected dependencies are already satisfied.",
        )

    if approval_confirmation is None:
        return SetupReport(
            status="approval_required",
            plan=plan,
            downloads=(),
            execution=None,
            manifest=manifest,
            manifest_save_requested=False,
            message=(
                "Review the installation plan and provide explicit "
                "approval before setup can continue."
            ),
        )

    approval: InstallationApproval = approve_installation_plan(
        plan,
        approval_confirmation,
    )

    package_directory = Path(package_directory).expanduser()

    artifacts: dict[str, PackageArtifact] = {}
    download_records: list[DownloadRecord] = []

    for item in installation_items:
        spec = package_specs.get(item.component_id)

        if spec is None:
            record = DownloadRecord(
                component_id=item.component_id,
                status="failed",
                source_host="not-configured",
                filename="",
                path=None,
                sha256=None,
                size_bytes=None,
                message="No package definition was configured.",
            )
            download_records.append(record)

            if history_path is not None:
                save_download_record(record, history_path)

            continue

        if spec.component_id != item.component_id:
            error = ValueError("Package definition does not match the planned component.")
            record = _failed_download_record(spec, error)
            download_records.append(record)

            if history_path is not None:
                save_download_record(record, history_path)

            continue

        try:
            result = download_service(
                spec=spec,
                destination=package_directory,
                allowed_hosts=allowed_hosts,
            )

            artifacts[item.component_id] = result.artifact
            download_records.append(result.record)

            if history_path is not None:
                save_download_record(result.record, history_path)

        except Exception as error:
            record = _failed_download_record(spec, error)
            download_records.append(record)

            if history_path is not None:
                save_download_record(record, history_path)

    router = ProviderRouter(providers)

    execution = execute_installation_plan(
        plan=plan,
        approval=approval,
        provider=router,
        artifacts=artifacts,
    )

    updated_manifest = record_installation_outcomes(
        manifest,
        execution.results,
    )

    manifest_save_requested = False

    if manifest_path is not None:
        if save_manifest_callback is None:
            raise ValueError(
                "A manifest save callback is required when a manifest path is supplied."
            )

        save_manifest_callback(
            updated_manifest,
            Path(manifest_path),
        )
        manifest_save_requested = True

    has_failures = any(record.status == "failed" for record in download_records) or any(
        result.status == "failed" for result in execution.results
    )

    if has_failures:
        status = "partially_completed"
        message = (
            "Setup finished with some failures. Successful installations "
            "were recorded; failed components require attention."
        )
    else:
        status = "completed"
        message = "All selected dependencies were installed and verified."

    return SetupReport(
        status=status,
        plan=plan,
        downloads=tuple(download_records),
        execution=execution,
        manifest=updated_manifest,
        manifest_save_requested=manifest_save_requested,
        message=message,
    )
