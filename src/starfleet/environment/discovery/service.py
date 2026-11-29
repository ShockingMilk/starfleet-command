"""Environment discovery orchestration."""

from starfleet.environment.discovery.memory import discover_memory
from starfleet.environment.discovery.models import EnvironmentReport
from starfleet.environment.discovery.software import detect_installed_software
from starfleet.environment.discovery.storage import discover_storage_volumes
from starfleet.environment.discovery.system import discover_system


def discover_environment() -> EnvironmentReport:
    """Collect a read-only snapshot of the current environment."""

    return EnvironmentReport(
        system=discover_system(),
        memory=discover_memory(),
        storage_volumes=discover_storage_volumes(),
        software=detect_installed_software(),
    )
