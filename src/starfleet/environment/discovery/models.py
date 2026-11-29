"""Data models used by environment discovery."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SystemInfo:
    """Basic operating-system and hardware architecture information."""

    operating_system: str
    operating_system_version: str
    architecture: str
    machine: str
    python_version: str


@dataclass(frozen=True)
class MemoryInfo:
    """Physical memory information."""

    total_bytes: int | None
    available_bytes: int | None


@dataclass(frozen=True)
class StorageVolume:
    """Information about an accessible storage volume."""

    name: str
    mount_point: str
    total_bytes: int
    used_bytes: int
    free_bytes: int

    @property
    def usage_percent(self) -> float:
        """Return the percentage of storage currently in use."""

        if self.total_bytes <= 0:
            return 0.0

        return round((self.used_bytes / self.total_bytes) * 100, 2)


@dataclass(frozen=True)
class SoftwareDetection:
    """Information about a detected software component."""

    component_id: str
    display_name: str
    status: str
    version: str | None
    executable_path: str | None
    install_location: str | None
    detection_source: str
    details: str | None = None


@dataclass(frozen=True)
class EnvironmentReport:
    """Combined system environment discovery results."""

    system: SystemInfo
    memory: MemoryInfo
    storage_volumes: tuple[StorageVolume, ...]
    software: tuple[SoftwareDetection, ...] = ()
