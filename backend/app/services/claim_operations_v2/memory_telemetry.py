from __future__ import annotations

from typing import Any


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
