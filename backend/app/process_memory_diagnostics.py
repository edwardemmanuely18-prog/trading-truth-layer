from __future__ import annotations

import sys
from typing import Any


_MODULE_GROUPS: dict[str, tuple[str, ...]] = {
    "routes": ("app.api.routes.",),
    "pdf": ("app.services.pdf.",),
    "claim_ops": ("app.services.claim_operations_v2",),
    "trust_intelligence": ("app.services.trust_intelligence_v2.",),
    "analytics_v2": ("app.services.analytics_v2.",),
    "performance_v2": ("app.services.performance_v2.",),
    "ptl": (
        "app.services.public_trust_layer_v2.",
        "app.api.routes.public_trust_layer_v2",
        "app.api.routes.ptl_",
    ),
    "artifact_integrity": ("app.services.artifact_integrity_v2.",),
}


def process_memory_snapshot() -> dict[str, float] | None:
    """Read resident and peak RSS from Linux procfs without extra dependencies."""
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
                field = "rss_mib" if key == "VmRSS" else "peak_rss_mib"
                values[field] = round(kilobytes / 1024.0, 2)
    except (OSError, ValueError, UnicodeError):
        return None

    return values or None


def loaded_module_counts() -> dict[str, int]:
    """Count loaded application modules by subsystem without importing them."""
    names = tuple(sys.modules)
    counts = {"total": len(names)}
    for group, prefixes in _MODULE_GROUPS.items():
        counts[group] = sum(
            1
            for name in names
            if any(name.startswith(prefix) for prefix in prefixes)
        )
    return counts


def emit_process_memory_snapshot(stage: str) -> dict[str, Any]:
    """Emit a lightweight RSS and module-footprint observation at a known stage."""
    stage_name = "".join(
        character
        for character in str(stage)
        if character.isascii() and (character.isalnum() or character in "_-")
    )[:64] or "unknown"

    memory = process_memory_snapshot()
    modules = loaded_module_counts()
    fields = [f"stage={stage_name}"]
    if memory is None:
        fields.extend(("rss_mib=unavailable", "peak_rss_mib=unavailable"))
    else:
        fields.append(f"rss_mib={memory.get('rss_mib', 'unavailable')}")
        fields.append(f"peak_rss_mib={memory.get('peak_rss_mib', 'unavailable')}")
    fields.extend(
        f"{name}_modules={count}"
        for name, count in modules.items()
    )
    print("[PROCESS_MEMORY][STARTUP] " + " ".join(fields), flush=True)
    return {"stage": stage_name, "memory": memory, "modules": modules}
