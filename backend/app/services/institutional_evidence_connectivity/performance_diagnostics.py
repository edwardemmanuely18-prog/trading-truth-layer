"""Opt-in, aggregate-only performance logging for IEC/UEA/Registry acquisition.

Set ``TTL_PERF_LOGGING=1`` in the backend process environment before startup to
emit ``TTL_PERF`` timing events to stderr. When disabled, these diagnostics do
not change the application's logging configuration or emit records.
"""
from __future__ import annotations

import logging
import os
import re
import sys


_PERF_ENABLED = os.environ.get("TTL_PERF_LOGGING", "").strip().lower() in {
    "1", "true", "yes", "on",
}
_COMPONENT_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def get_performance_logger(component: str) -> logging.Logger:
    """Return a dedicated diagnostic logger with no effect on normal app logs."""
    safe_component = _COMPONENT_RE.sub("_", str(component))[:160] or "unknown"
    logger = logging.getLogger(f"ttl.performance.{safe_component}")
    logger.propagate = False

    if not _PERF_ENABLED:
        logger.disabled = True
        return logger

    logger.disabled = False
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setLevel(logging.INFO)
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s %(message)s",
        ))
        logger.addHandler(handler)
    return logger
