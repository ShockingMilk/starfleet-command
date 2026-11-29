"""Windows executable installer provider."""

import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from starfleet.environment.installation.artifacts import VerifiedPackage
from starfleet.environment.installation.planning import InstallationPlanItem
from starfleet.environment.installation.providers import (
    InstallationOutcome,
    InstallationProvider,
)


@dataclass(frozen=True)
class WindowsInstallerConfiguration:
    """Trusted configuration for a Windows executable installer."""

    installer_arguments: tuple[str, ...]
    verification_executable: str
    verification_arguments: tuple[str, ...]
    version_pattern: str
    install_location: Path
    timeout_seconds: int = 3600


class WindowsInstallerProvider(InstallationProvider):
    """Run a verified Windows installer and verify its result."""

    def __init__(
        self,
        configuration: WindowsInstallerConfiguration,
        *,
        runner: Callable = subprocess.run,
        platform_name: str | None = None,
        version_verifier: Callable[[], str] | None = None,
    ) -> None:
        self.configuration = configuration
        self.runner = runner
        self.platform_name = platform_name or os.name
        self.version_verifier = version_verifier

        if configuration.timeout_seconds <= 0:
            raise ValueError("Installer timeout must be greater than zero.")

        if not configuration.verification_executable and version_verifier is None:
            raise ValueError("A verification executable or version verifier is required.")

        try:
            re.compile(configuration.version_pattern)
        except re.error as error:
            raise ValueError("Invalid version verification pattern.") from error

    @staticmethod
    def _version_parts(version: str) -> tuple[int, ...]:
        """Convert a numeric version into comparable integer parts."""

        match = re.match(r"^\s*(\d+(?:\.\d+)*)", version)

        if not match:
            raise ValueError(f"Unsupported version format: {version}")

        return tuple(int(part) for part in match.group(1).split("."))

    def _resolve_verification_executable(self) -> str:
        """Resolve the configured verification executable."""

        executable = self.configuration.verification_executable
        configured_path = Path(executable)

        if configured_path.is_absolute():
            if not configured_path.is_file():
                raise FileNotFoundError(f"Verification executable not found: {configured_path}")

            return str(configured_path)

        resolved = shutil.which(executable)

        if resolved is None:
            raise FileNotFoundError(f"Verification command not found: {executable}")

        return resolved

    def _verify_version(self) -> str:
        """Run the configured verification strategy."""

        if self.version_verifier is not None:
            verification_output = self.version_verifier()
        else:
            verification_executable = self._resolve_verification_executable()

            verification_command = [
                verification_executable,
                *self.configuration.verification_arguments,
            ]

            verification_result = self.runner(
                verification_command,
                shell=False,
                timeout=30,
                capture_output=True,
                text=True,
                check=False,
            )

            if verification_result.returncode != 0:
                raise RuntimeError(
                    "Installer completed, but software verification failed: "
                    f"{verification_result.stderr or verification_result.stdout}"
                )

            verification_output = verification_result.stdout + "\n" + verification_result.stderr

        match = re.search(
            self.configuration.version_pattern,
            verification_output,
        )

        if match is None:
            raise RuntimeError("Software was detected, but its version could not be verified.")

        return match.group(1) if match.lastindex else match.group(0)

    def install(
        self,
        item: InstallationPlanItem,
        package: VerifiedPackage,
        destination: Path,
    ) -> InstallationOutcome:
        """Run the installer and verify the installed software."""

        if self.platform_name != "nt":
            raise OSError("The Windows installer provider can only run on Windows.")

        if item.status != "install_required":
            raise ValueError("The installation plan item is not marked for installation.")

        if package.component_id != item.component_id:
            raise ValueError("Verified package does not match the planned component.")

        installer_path = package.path.resolve()

        if not installer_path.is_file():
            raise FileNotFoundError(f"Installer package not found: {installer_path}")

        if installer_path.suffix.casefold() != ".exe":
            raise ValueError("WindowsInstallerProvider accepts .exe packages only.")

        install_command = [
            str(installer_path),
            *self.configuration.installer_arguments,
        ]

        installer_result = self.runner(
            install_command,
            shell=False,
            timeout=self.configuration.timeout_seconds,
            capture_output=True,
            text=True,
            check=False,
        )

        if installer_result.returncode != 0:
            output = (
                installer_result.stderr
                or installer_result.stdout
                or "No installer output was provided."
            )

            raise RuntimeError(
                "Windows installer returned exit code "
                f"{installer_result.returncode}: {output.strip()}"
            )

        installed_version = self._verify_version()

        installed_parts = self._version_parts(installed_version)
        required_parts = self._version_parts(item.minimum_version)

        if installed_parts < required_parts:
            raise RuntimeError(
                f"Installed version {installed_version} does not satisfy "
                f"the required minimum {item.minimum_version}."
            )

        return InstallationOutcome(
            component_id=item.component_id,
            status="installed",
            version=installed_version,
            install_location=str(self.configuration.install_location.expanduser()),
            message=("Installer completed and the installed software passed version verification."),
        )
