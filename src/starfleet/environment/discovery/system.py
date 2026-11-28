"""Operating-system and architecture discovery."""

import platform
import sys

from starfleet.environment.discovery.models import SystemInfo


def discover_system() -> SystemInfo:
    """Collect basic operating-system and Python information."""

    return SystemInfo(
        operating_system=platform.system(),
        operating_system_version=platform.version(),
        architecture=platform.architecture()[0],
        machine=platform.machine(),
        python_version=sys.version.split()[0],
    )
