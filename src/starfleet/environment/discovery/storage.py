"""Storage volume discovery."""

import ctypes
import os
from pathlib import Path
import shutil

from starfleet.environment.discovery.models import StorageVolume

_IGNORED_FILESYSTEMS = {
    "autofs",
    "cgroup",
    "cgroup2",
    "devpts",
    "devtmpfs",
    "fusectl",
    "mqueue",
    "proc",
    "pstore",
    "securityfs",
    "sysfs",
}


def _windows_mount_points() -> list[str]:
    """Return available Windows logical drive roots."""

    drive_mask = ctypes.windll.kernel32.GetLogicalDrives()

    if not drive_mask:
        return []

    return [
        f"{chr(65 + index)}:\\"
        for index in range(26)
        if drive_mask & (1 << index)
    ]


def _posix_mount_points() -> list[str]:
    """Return usable POSIX mount points."""

    mounts_file = Path("/proc/self/mounts")

    if mounts_file.is_file():
        mount_points: list[str] = []

        try:
            for line in mounts_file.read_text(encoding="utf-8").splitlines():
                fields = line.split()

                if len(fields) < 3:
                    continue

                mount_point = (
                    fields[1]
                    .replace("\\040", " ")
                    .replace("\\011", "\t")
                    .replace("\\134", "\\")
                )
                filesystem = fields[2]

                if filesystem in _IGNORED_FILESYSTEMS:
                    continue

                if mount_point.startswith(("/proc/", "/sys/", "/dev/")):
                    continue

                mount_points.append(mount_point)

            if mount_points:
                return mount_points

        except OSError:
            pass

    candidates = ["/", str(Path.home())]

    return list(dict.fromkeys(candidates))


def _candidate_mount_points() -> list[str]:
    """Return mount points appropriate to the current operating system."""

    if os.name == "nt":
        return _windows_mount_points()

    return _posix_mount_points()


def discover_storage_volumes() -> tuple[StorageVolume, ...]:
    """Discover accessible storage volumes and their capacity."""

    volumes: list[StorageVolume] = []
    discovered_devices: set[int] = set()

    for mount_point in _candidate_mount_points():
        path = Path(mount_point)

        try:
            if not path.exists():
                continue

            device_id = path.stat().st_dev

            # Avoid reporting the same physical filesystem multiple times.
            if device_id in discovered_devices:
                continue

            usage = shutil.disk_usage(path)

            volumes.append(
                StorageVolume(
                    name=mount_point,
                    mount_point=str(path),
                    total_bytes=usage.total,
                    used_bytes=usage.used,
                    free_bytes=usage.free,
                )
            )

            discovered_devices.add(device_id)

        except (OSError, PermissionError):
            continue

    return tuple(volumes)
