from __future__ import annotations

import ctypes
import gc
import re
import sys
from typing import Any


_UCS_READ_PATH = re.compile(r"^/api/workspaces/\d+/claims/\d+/ucs$")
UCS_READ_MEMORY_RECLAIM_THRESHOLD_MIB = 460.0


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


def reclaim_process_heap_if_needed(
    *,
    threshold_mib: float = UCS_READ_MEMORY_RECLAIM_THRESHOLD_MIB,
) -> dict[str, Any] | None:
    """Collect and trim only after RSS reaches the configured memory-pressure threshold.

    The caller must invoke this after the full HTTP response body has been sent,
    so route-local snapshot and JSON serialization references have been released.
    This function only reclaims unreachable Python objects and allocator pages;
    it never mutates canonical claim, evidence, revision, or certificate data.
    """
    threshold = float(threshold_mib)
    if threshold <= 0:
        raise ValueError("threshold_mib must be positive.")

    memory_before = process_memory_snapshot()
    if memory_before is None:
        return None
    rss_before = memory_before.get("rss_mib")
    if rss_before is None or rss_before < threshold:
        return None

    collected = gc.collect()
    memory_before_trim = process_memory_snapshot()
    trim_result = trim_process_heap()
    memory_after = process_memory_snapshot()
    return {
        "threshold_mib": threshold,
        "memory_before": memory_before,
        "memory_before_heap_trim": memory_before_trim,
        "memory_after": memory_after,
        "gc_collected_objects": int(collected),
        "heap_trim_result": trim_result,
    }


class UcsReadMemoryReclamationMiddleware:
    """Trim unreachable UCS read-response allocations after the final body chunk.

    The middleware is deliberately limited to the exact authenticated UCS
    claim-read route. It does not alter response bytes, headers, status codes,
    database state, or unrelated requests.
    """

    def __init__(
        self,
        app: Any,
        *,
        threshold_mib: float = UCS_READ_MEMORY_RECLAIM_THRESHOLD_MIB,
    ) -> None:
        self.app = app
        self.threshold_mib = float(threshold_mib)
        if self.threshold_mib <= 0:
            raise ValueError("threshold_mib must be positive.")

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if (
            scope.get("type") != "http"
            or str(scope.get("method") or "").upper() != "GET"
            or not _UCS_READ_PATH.fullmatch(str(scope.get("path") or ""))
        ):
            await self.app(scope, receive, send)
            return

        response_body_completed = False

        async def track_response_completion(message: dict[str, Any]) -> None:
            nonlocal response_body_completed
            await send(message)
            if (
                message.get("type") == "http.response.body"
                and not bool(message.get("more_body", False))
            ):
                response_body_completed = True

        await self.app(scope, receive, track_response_completion)
        if not response_body_completed:
            return

        # Run after the wrapped ASGI application returns, not while the response
        # object is still executing its final send call. Route locals and response
        # serialization buffers can then become unreachable before collection.
        try:
            report = reclaim_process_heap_if_needed(
                threshold_mib=self.threshold_mib,
            )
            if report is not None:
                print(
                    "[UCS DEBUG][READ][POST_RESPONSE_MEMORY_RECLAIM]",
                    report,
                    flush=True,
                )
        except Exception as exc:
            # Best-effort memory management must never fail a completed read.
            print(
                "[UCS DEBUG][READ][POST_RESPONSE_MEMORY_RECLAIM_WARNING]",
                {"error_type": type(exc).__name__},
                flush=True,
            )
