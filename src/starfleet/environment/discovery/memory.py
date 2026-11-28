"""Physical memory discovery."""

import ctypes
import os

from starfleet.environment.discovery.models import MemoryInfo


def _discover_windows_memory() -> MemoryInfo:
    """Read memory information using the Windows GlobalMemoryStatusEx API."""

    class MemoryStatusEx(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = MemoryStatusEx()
    status.dwLength = ctypes.sizeof(MemoryStatusEx)

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return MemoryInfo(total_bytes=None, available_bytes=None)

    return MemoryInfo(
        total_bytes=status.ullTotalPhys,
        available_bytes=status.ullAvailPhys,
    )


def _discover_posix_memory() -> MemoryInfo:
    """Read memory information using POSIX system configuration values."""

    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
        total_pages = os.sysconf("SC_PHYS_PAGES")
        available_pages = os.sysconf("SC_AVPHYS_PAGES")

        return MemoryInfo(
            total_bytes=page_size * total_pages,
            available_bytes=page_size * available_pages,
        )

    except (AttributeError, OSError, ValueError):
        return MemoryInfo(total_bytes=None, available_bytes=None)


def discover_memory() -> MemoryInfo:
    """Discover physical memory without modifying the system."""

    if os.name == "nt":
        return _discover_windows_memory()

    return _discover_posix_memory()
