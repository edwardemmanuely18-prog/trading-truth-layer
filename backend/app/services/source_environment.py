"""Canonical source deployment-environment vocabulary shared by acquisition and claim scope.

This classifies the environment a source declares for a record. It is separate
from trading-account environment and is never an assertion of source authority,
record authenticity or claim sufficiency.
"""
from __future__ import annotations

import re
from typing import Any

SOURCE_ENVIRONMENT_CLASSIFICATION_VERSION = "1.0"
SOURCE_ENVIRONMENT_VALUES = frozenset({
    "PRODUCTION", "DEMO", "UAT", "TEST", "SANDBOX", "STAGING",
    "DEVELOPMENT", "SIMULATION", "UNKNOWN", "OTHER",
})

_ALIASES = {
    "PROD": "PRODUCTION", "PROD_LIVE": "PRODUCTION", "LIVE": "PRODUCTION", "REAL": "PRODUCTION",
    "PAPER": "DEMO", "PAPER_TRADING": "DEMO", "DEMO_TRADING": "DEMO",
    "QA": "TEST", "TESTING": "TEST", "QUALITY_ASSURANCE": "TEST",
    "INTEGRATION_TEST": "TEST", "SIT": "TEST", "FIT": "TEST",
    "STAGE": "STAGING", "PREPROD": "STAGING", "PRE_PROD": "STAGING",
    "DEV": "DEVELOPMENT", "LOCAL_DEV": "DEVELOPMENT",
    "SIM": "SIMULATION", "SIMULATED": "SIMULATION",
    "UNSPECIFIED": "UNKNOWN", "N_A": "UNKNOWN", "NA": "UNKNOWN",
}


def _token(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", str(value or "").strip().upper()).strip("_")


def normalize_source_environment(value: Any, *, label: Any = None) -> tuple[str, str | None]:
    """Return canonical environment and recoverable source/configuration label."""
    raw = str(value).strip() if value is not None else ""
    raw_label = str(label).strip() if label is not None and str(label).strip() else None
    if raw_label is None and raw:
        raw_label = None if _token(raw) in {"UNKNOWN", "UNSPECIFIED", "N_A", "NA"} else raw
    if not raw:
        return "UNKNOWN", raw_label
    token = _token(raw)
    if token in {"", "UNKNOWN", "UNSPECIFIED", "N_A", "NA"}:
        canonical = "UNKNOWN"
    else:
        candidate = _ALIASES.get(token, token)
        canonical = candidate if candidate in SOURCE_ENVIRONMENT_VALUES else "OTHER"
    return canonical, raw_label


def normalize_source_environment_scope(value: Any) -> str:
    """Validate a claim's environment filter value without collapsing arbitrary labels to OTHER.

    Scope configuration accepts a canonical category or a known alias. A caller
    must use explicit OTHER/UNKNOWN categories when it intends to include those
    classes; arbitrary vendor labels are metadata, not canonical scope values.
    """
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("Source-environment scope values cannot be empty.")
    token = _token(raw)
    canonical, _ = normalize_source_environment(raw)
    if canonical == "OTHER" and token != "OTHER":
        raise ValueError(
            f"Unsupported source-environment scope value: {raw!r}. "
            "Use a canonical environment category or a documented alias."
        )
    return canonical
