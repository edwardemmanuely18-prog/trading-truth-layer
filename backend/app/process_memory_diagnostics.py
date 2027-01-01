from __future__ import annotations

import re
import sys
import time
from typing import Any


_MODULE_GROUPS: dict[str, tuple[str, ...]] = {
    "routes": ("app.api.routes.",),
    "pdf": (
        "app.services.pdf.",
        "app.services.reporting_v2.",
        "app.api.routes.reports",
    ),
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
    "numpy": ("numpy",),
    "pandas": ("pandas",),
    "pillow": ("PIL",),
    "playwright": ("playwright",),
    "reportlab": ("reportlab",),
    "boto": ("boto3", "botocore"),
    "grpc": ("grpc",),
    "twisted": ("twisted",),
    "lxml": ("lxml",),
    "yfinance": ("yfinance",),
    "ib_insync": ("ib_insync",),
}


def _safe_route_signature(scope: dict[str, Any]) -> str:
    """Return a path signature with common identifier-shaped segments redacted."""
    route = scope.get("route")
    route_template = getattr(route, "path", None)
    if route_template:
        return str(route_template)[:160]

    raw_path = str(scope.get("path") or "/")
    segments = raw_path.split("/")
    safe_segments: list[str] = []
    for segment in segments:
        if not segment:
            safe_segments.append(segment)
        elif (
            re.fullmatch(r"[0-9]+", segment)
            or re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-8][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}", segment)
            or "@" in segment
            or len(segment) > 48
        ):
            safe_segments.append("{param}")
        else:
            safe_segments.append(segment)
    return "/".join(safe_segments)[:160] or "/"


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



class ProcessMemoryRequestTelemetryMiddleware:
    """Report route-level resident-memory deltas when they may explain OOM risk.

    This is observability only: it does not change request admission, response
    bytes, cache contents, or application data. Route templates are logged
    instead of concrete paths so workspace and claim identifiers are omitted.
    """

    def __init__(
        self,
        app: Any,
        *,
        min_delta_mib: float = 4.0,
        high_rss_mib: float = 480.0,
    ) -> None:
        self.app = app
        self.min_delta_mib = float(min_delta_mib)
        self.high_rss_mib = float(high_rss_mib)
        if self.min_delta_mib < 0 or self.high_rss_mib <= 0:
            raise ValueError("Request memory telemetry thresholds are invalid.")

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        started_at = time.perf_counter()
        memory_before = process_memory_snapshot()
        status_code: int | None = None

        async def capture_status(message: dict[str, Any]) -> None:
            nonlocal status_code
            if message.get("type") == "http.response.start":
                try:
                    status_code = int(message.get("status", 0))
                except (TypeError, ValueError):
                    status_code = None
            await send(message)

        error_type: str | None = None
        try:
            await self.app(scope, receive, capture_status)
        except Exception as exc:
            error_type = type(exc).__name__
            raise
        finally:
            memory_after = process_memory_snapshot()
            if memory_before is not None and memory_after is not None:
                rss_before = memory_before.get("rss_mib")
                rss_after = memory_after.get("rss_mib")
                peak_before = memory_before.get("peak_rss_mib")
                peak_after = memory_after.get("peak_rss_mib")
                if rss_before is not None and rss_after is not None:
                    rss_delta = round(rss_after - rss_before, 2)
                    peak_delta = (
                        round(peak_after - peak_before, 2)
                        if peak_before is not None and peak_after is not None
                        else None
                    )
                    peak_growth = peak_delta is not None and peak_delta >= self.min_delta_mib
                    if (
                        rss_delta >= self.min_delta_mib
                        or peak_growth
                        or rss_after >= self.high_rss_mib
                    ):
                        route_template = _safe_route_signature(scope)
                        method = str(scope.get("method") or "UNKNOWN").upper()[:12]
                        duration_ms = round((time.perf_counter() - started_at) * 1000.0, 2)
                        peak_rss = peak_after if peak_after is not None else "unavailable"
                        print(
                            "[PROCESS_MEMORY][REQUEST] "
                            f"method={method} route={route_template} status={status_code or 'unknown'} "
                            f"error_type={error_type or 'none'} "
                            f"rss_before_mib={rss_before} rss_after_mib={rss_after} "
                            f"rss_delta_mib={rss_delta} peak_rss_before_mib={peak_before or 'unavailable'} "
                            f"peak_rss_after_mib={peak_rss} peak_rss_delta_mib={peak_delta if peak_delta is not None else 'unavailable'} "
                            f"duration_ms={duration_ms}",
                            flush=True,
                        )
