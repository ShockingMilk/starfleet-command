"""Windows executable installer provider."""

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from starfleet.environment.installation.artifacts import (
    VerifiedPackage,
    verify_existing_package,
)
from starfleet.environment.installation.planning import InstallationPlanItem
from starfleet.environment.installation.providers import (
    InstallationOutcome,
    InstallationProvider,
)
from starfleet.environment.installation.versioning import (
    version_parts,
    version_satisfies_minimum,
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
    installer_mode: str = "unattended"
    success_exit_codes: tuple[int, ...] = (0,)
    verification_identity: str | None = None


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

        if not isinstance(configuration.install_location, Path):
            raise TypeError(
                "Installer location must be a pathlib.Path."
            )

        if (
            isinstance(configuration.timeout_seconds, bool)
            or not isinstance(configuration.timeout_seconds, int)
            or configuration.timeout_seconds <= 0
        ):
            raise ValueError(
                "Installer timeout must be a positive integer."
            )

        if configuration.installer_mode not in {
            "interactive",
            "unattended",
        }:
            raise ValueError(
                "Installer mode must be interactive or unattended."
            )

        if not configuration.installer_arguments or not all(
            isinstance(argument, str)
            for argument in configuration.installer_arguments
        ):
            raise ValueError(
                "Installer arguments must be a tuple of strings."
            )

        if not all(
            isinstance(argument, str)
            for argument in configuration.verification_arguments
        ):
            raise ValueError(
                "Verification arguments must be strings."
            )

        if not isinstance(
            configuration.verification_executable,
            str,
        ):
            raise TypeError(
                "Verification executable must be a string."
            )

        if (
            not configuration.verification_executable
            and version_verifier is None
        ):
            raise ValueError(
                "A verification executable or version verifier is required."
            )

        if not configuration.success_exit_codes:
            raise ValueError(
                "At least one successful installer exit code is required."
            )

        if any(
            isinstance(code, bool) or not isinstance(code, int)
            for code in configuration.success_exit_codes
        ):
            raise ValueError(
                "Installer success exit codes must be integers."
            )

        if len(set(configuration.success_exit_codes)) != len(
            configuration.success_exit_codes
        ):
            raise ValueError(
                "Installer success exit codes must be unique."
            )

        try:
            compiled_pattern = re.compile(
                configuration.version_pattern
            )
        except (re.error, TypeError) as error:
            raise ValueError(
                "Invalid version verification pattern."
            ) from error

        if compiled_pattern.groups > 1:
            raise ValueError(
                "Version verification pattern may contain at most one group."
            )

    @staticmethod
    def _version_parts(version: str) -> tuple[int, ...]:
        """Convert a strict numeric version into integer components."""

        return version_parts(version)

    def approval_identity(self) -> str:
        """Return a deterministic identity containing all installer settings."""

        configuration = self.configuration

        if configuration.verification_identity:
            verifier_identity = configuration.verification_identity

        elif self.version_verifier is not None:
            verifier = self.version_verifier
            verifier_identity = (
                f"{getattr(verifier, '__module__', type(verifier).__module__)}."
                f"{getattr(verifier, '__qualname__', type(verifier).__qualname__)}"
            )

        else:
            verifier_identity = "executable"

        identity = {
            "provider": (
                f"{type(self).__module__}.{type(self).__qualname__}"
            ),
            "installer_arguments": list(
                configuration.installer_arguments
            ),
            "verification_executable": (
                configuration.verification_executable
            ),
            "verification_arguments": list(
                configuration.verification_arguments
            ),
            "version_pattern": configuration.version_pattern,
            "install_location": str(
                configuration.install_location.expanduser()
            ),
            "timeout_seconds": configuration.timeout_seconds,
            "installer_mode": configuration.installer_mode,
            "success_exit_codes": list(
                configuration.success_exit_codes
            ),
            "verification_identity": verifier_identity,
        }

        return json.dumps(
            identity,
            sort_keys=True,
            separators=(",", ":"),
        )

    def _resolve_verification_executable(self) -> str:
        """Resolve the configured verification executable."""

        executable = self.configuration.verification_executable
        configured_path = Path(executable)

        if configured_path.is_absolute():
            if not configured_path.is_file():
                raise FileNotFoundError(
                    f"Verification executable not found: {configured_path}"
                )

            return str(configured_path)

        resolved = shutil.which(executable)

        if resolved is None:
            raise FileNotFoundError(
                f"Verification command not found: {executable}"
            )

        return resolved

    def _verify_version(self) -> str:
        """Run the configured verification strategy."""

        if self.version_verifier is not None:
            verification_output = self.version_verifier()

        else:
            verification_executable = (
                self._resolve_verification_executable()
            )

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
                    "Installed software version verification failed."
                )

            verification_output = (
                (verification_result.stdout or "")
                + "\n"
                + (verification_result.stderr or "")
            )

        if not isinstance(verification_output, str):
            raise TypeError(
                "Version verifier must return text."
            )

        match = re.search(
            self.configuration.version_pattern,
            verification_output,
        )

        if match is None:
            raise RuntimeError(
                "Software was detected, but its version could not be verified."
            )

        version = (
            match.group(1)
            if match.lastindex
            else match.group(0)
        ).strip()

        # Validate the complete captured version.
        version_parts(version)

        # Do not accept a valid-looking prefix followed by a suffix.
        if match.end() < len(verification_output):
            next_character = verification_output[match.end()]

            if next_character.isalnum() or next_character in ".+-_":
                raise ValueError(
                    "Verified version contains an unsupported suffix."
                )

        return version

    def install(
        self,
        item: InstallationPlanItem,
        package: VerifiedPackage,
        destination: Path,
    ) -> InstallationOutcome:
        """Run the installer and verify the installed software."""

        if self.platform_name != "nt":
            raise OSError(
                "The Windows installer provider can only run on Windows."
            )

        if item.status not in {
            "install_required",
            "version_incompatible",
        }:
            raise ValueError(
                "The installation plan item is not marked for installation."
            )

        if package.component_id != item.component_id:
            raise ValueError(
                "Verified package does not match the planned component."
            )

        if not isinstance(destination, Path):
            raise TypeError(
                "Installation destination must be a pathlib.Path."
            )

        installer_path = package.path

        # Check package type before integrity verification so the caller
        # receives the most useful error for an unsupported installer.
        if installer_path.suffix.casefold() != ".exe":
            raise ValueError(
                "WindowsInstallerProvider accepts .exe packages only."
            )

        verify_existing_package(package)

        install_command = [
            str(installer_path),
            *self.configuration.installer_arguments,
        ]

        common_arguments = {
            "shell": False,
            "timeout": self.configuration.timeout_seconds,
            "check": False,
        }

        if self.configuration.installer_mode == "interactive":
            installer_result = self.runner(
                install_command,
                **common_arguments,
            )

        else:
            installer_result = self.runner(
                install_command,
                capture_output=True,
                text=True,
                **common_arguments,
            )

        if (
            installer_result.returncode
            not in self.configuration.success_exit_codes
        ):
            raise RuntimeError(
                f"Windows installer failed with exit code "
                f"{installer_result.returncode}."
            )

        installed_version = self._verify_version()

        if not version_satisfies_minimum(
            installed_version,
            item.minimum_version,
        ):
            raise RuntimeError(
                f"Installed version {installed_version} does not satisfy "
                f"the required minimum {item.minimum_version}."
            )

        return InstallationOutcome(
            component_id=item.component_id,
            status="installed",
            version=installed_version,
            install_location=str(
                self.configuration.install_location.expanduser()
            ),
            message=(
                "Installer completed and the installed software passed "
                "version verification."
            ),
        )
