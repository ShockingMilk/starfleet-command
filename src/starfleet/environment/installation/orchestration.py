"""Unified dependency setup orchestration."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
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
    DEFAULT_SAFETY_RESERVE_BYTES,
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

        return tuple(
            result
            for result in self.execution.results
            if result.status == "installed"
        )

    @property
    def failed_installations(self) -> tuple[InstallationOutcome, ...]:
        """Return installation operations that failed."""

        if self.execution is None:
            return ()

        return tuple(
            result
            for result in self.execution.results
            if result.status == "failed"
        )

    @property
    def failed_downloads(self) -> tuple[DownloadRecord, ...]:
        """Return package downloads that failed."""

        return tuple(
            record for record in self.downloads if record.status == "failed"
        )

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

    def approval_identity(self) -> str:
        """Return a stable identity for the complete provider configuration."""

        identities = []

        for component_id, provider in sorted(self.providers.items()):
            identity = provider.approval_identity()

            if not isinstance(identity, str) or not identity.strip():
                raise ValueError(
                    f"Provider for {component_id} has an invalid approval identity."
                )

            identities.append(
                {
                    "component_id": component_id,
                    "identity": identity,
                }
            )

        import json

        return json.dumps(
            identities,
            sort_keys=True,
            separators=(",", ":"),
        )

    def install(
        self,
        item,
        package,
        destination: Path,
    ) -> InstallationOutcome:
        """Dispatch an installation to its component provider."""

        provider = self.providers.get(item.component_id)

        if provider is None:
            raise LookupError(
                f"No installation provider configured for {item.component_id}."
            )

        return provider.install(
            item=item,
            package=package,
            destination=destination,
        )


def _failed_download_record(
    spec: DownloadSpec,
    error: Exception,
) -> DownloadRecord:
    """Create a failure record without exposing URL data or exception secrets."""

    try:
        parsed = urlsplit(spec.url)
        source_host = (parsed.hostname or "unknown").casefold()
    except (TypeError, ValueError):
        source_host = "unknown"

    filename = (
        spec.filename
        if isinstance(spec.filename, str) and spec.filename.strip()
        else "invalid-filename"
    )

    return DownloadRecord(
        component_id=spec.component_id,
        status="failed",
        source_host=source_host,
        filename=filename,
        path=None,
        sha256=None,
        size_bytes=None,
        message=f"Download failed ({type(error).__name__}).",
    )


def _build_approval_context(
    *,
    package_directory: Path,
    allowed_hosts: set[str] | frozenset[str],
    package_specs: Mapping[str, DownloadSpec],
    providers: Mapping[str, InstallationProvider],
    component_ids: Sequence[str],
) -> dict[str, Any]:
    """Build deterministic context for approval fingerprinting."""

    package_data = []

    for component_id in sorted(component_ids):
        spec = package_specs.get(component_id)

        if spec is None:
            package_data.append(
                {
                    "component_id": component_id,
                    "configured": False,
                }
            )
            continue

        package_data.append(
            {
                "component_id": spec.component_id,
                "configured": True,
                # The URL is only included in the approval fingerprint.
                # It is never written to a report or approval record.
                "url": spec.url,
                "filename": spec.filename,
                "expected_sha256": spec.expected_sha256,
                "expected_size_bytes": spec.expected_size_bytes,
                "max_size_bytes": spec.max_size_bytes,
            }
        )

    provider_data = []

    for component_id in sorted(component_ids):
        provider = providers.get(component_id)

        if provider is None:
            provider_data.append(
                {
                    "component_id": component_id,
                    "configured": False,
                }
            )
            continue

        identity = provider.approval_identity()

        if not isinstance(identity, str) or not identity.strip():
            raise ValueError(
                f"Provider for {component_id} has an invalid approval identity."
            )

        provider_data.append(
            {
                "component_id": component_id,
                "configured": True,
                "identity": identity,
            }
        )

    return {
        "package_directory": str(
            package_directory.expanduser().resolve(strict=False)
        ),
        "allowed_hosts": sorted(
            host.casefold().rstrip(".") for host in allowed_hosts
        ),
        "packages": package_data,
        "providers": provider_data,
    }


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
    safety_reserve_bytes: int = DEFAULT_SAFETY_RESERVE_BYTES,
    history_path: Path | None = None,
    save_manifest_callback: Callable[
        [InstallationManifest, Path], None
    ] | None = None,
    manifest_path: Path | None = None,
    download_service: Callable = download_package,
    allow_upgrades: bool = False,
) -> SetupReport:
    """Plan, approve, download, install, and record dependencies."""

    # Validate persistence requirements before planning, downloading,
    # or invoking an installation provider.
    if manifest_path is not None and save_manifest_callback is None:
        raise ValueError(
            "A manifest save callback is required when a manifest path is supplied."
        )

    if not isinstance(allow_upgrades, bool):
        raise TypeError("allow_upgrades must be a boolean.")

    if not isinstance(package_directory, Path):
        raise TypeError("Package directory must be a Path.")

    package_directory = package_directory.expanduser().resolve(strict=False)

    plan = create_installation_plan(
        dependencies=dependencies,
        detections=detections,
        destination=destination,
        package_directory=package_directory,
        safety_reserve_bytes=safety_reserve_bytes,
        allow_upgrades=allow_upgrades,
    )

    if not plan.ready_for_approval:
        if plan.requires_upgrade and not allow_upgrades:
            message = (
                "Setup is blocked because an existing installation is below "
                "the required version. Explicitly enable upgrades to proceed."
            )
        else:
            message = (
                "Setup is blocked because the plan requires review "
                "or available storage is insufficient."
            )

        return SetupReport(
            status="blocked",
            plan=plan,
            downloads=(),
            execution=None,
            manifest=manifest,
            manifest_save_requested=False,
            message=message,
        )

    installation_items = tuple(
        item
        for item in plan.items
        if item.status in {"install_required", "version_incompatible"}
    )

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

    approval_context = _build_approval_context(
        package_directory=package_directory,
        allowed_hosts=allowed_hosts,
        package_specs=package_specs,
        providers=providers,
        component_ids=[
            item.component_id for item in installation_items
        ],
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
        context=approval_context,
    )

    artifacts: dict[str, PackageArtifact] = {}
    download_records: list[DownloadRecord] = []

    for item in installation_items:
        spec = package_specs.get(item.component_id)

        if spec is None:
            record = DownloadRecord(
                component_id=item.component_id,
                status="failed",
                source_host="not-configured",
                filename="not-configured",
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
            error = ValueError(
                "Package definition does not match the planned component."
            )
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
                safety_reserve_bytes=safety_reserve_bytes,
            )

            if result.artifact.component_id != item.component_id:
                raise ValueError(
                    "Downloaded package does not match the planned component."
                )

            if result.record.component_id != item.component_id:
                raise ValueError(
                    "Download record does not match the planned component."
                )

            if result.record.status != "downloaded":
                raise ValueError(
                    "Download service did not report a successful download."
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
        approval_context=approval_context,
    )

    updated_manifest = record_installation_outcomes(
        manifest,
        execution.results,
    )

    manifest_save_requested = False

    if manifest_path is not None:
        # The callback was validated before any side effects.
        assert save_manifest_callback is not None

        save_manifest_callback(
            updated_manifest,
            Path(manifest_path),
        )
        manifest_save_requested = True

    has_failures = (
        any(record.status == "failed" for record in download_records)
        or any(result.status == "failed" for result in execution.results)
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
