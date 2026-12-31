from __future__ import annotations

import ctypes
import sys
from typing import Any


def trim_process_heap() -> int | None:
    """Ask glibc to return free heap pages to the OS after large object graphs are released.

    This is an opportunistic memory-pressure mitigation, not a correctness
    requirement. It does not change Python objects or application data. On
    non-Linux platforms, non-glibc runtimes, or restricted hosts, it safely
    returns None and leaves normal allocator behavior unchanged.
    """
    if not sys.platform.startswith("linux"):
        return None

    try:
        # CDLL(None) resolves symbols from the process' already-loaded C
        # runtime on glibc Linux. The explicit libc fallback covers runtimes
        # where the default process handle does not export malloc_trim.
        libc = ctypes.CDLL(None)
        malloc_trim = getattr(libc, "malloc_trim", None)
        if not callable(malloc_trim):
            libc = ctypes.CDLL("libc.so.6")
            malloc_trim = getattr(libc, "malloc_trim", None)
        if not callable(malloc_trim):
            return None

        malloc_trim.argtypes = [ctypes.c_size_t]
        malloc_trim.restype = ctypes.c_int
        return int(malloc_trim(0))
    except (AttributeError, OSError, TypeError, ValueError):
        return None


def process_memory_snapshot() -> dict[str, float] | None:
    """Return Linux process RSS/high-water RSS in MiB without external dependencies.

    Render's Linux runtime exposes these counters in /proc/self/status. Local
    Windows/macOS and restricted test environments return None rather than
    failing a business operation or adding a runtime dependency.
    """
    values: dict[str, float] = {}
    try:
        with open("/proc/self/status", "r", encoding="ascii") as handle:
            for line in handle:
                if not line.startswith(("VmRSS:", "VmHWM:")):
                    continue
                key, raw = line.split(":", 1)
                parts = raw.strip().split()
                if not parts:
                    continue
                kilobytes = float(parts[0])
                if kilobytes < 0:
                    continue
                name = "rss_mib" if key == "VmRSS" else "peak_rss_mib"
                values[name] = round(kilobytes / 1024.0, 2)
    except (OSError, ValueError, UnicodeError):
        return None

    if not values:
        return None
    return values
