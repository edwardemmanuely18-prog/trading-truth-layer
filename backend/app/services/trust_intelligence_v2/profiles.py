from __future__ import annotations

from typing import Final

TRUST_INTELLIGENCE_PILLARS: Final[tuple[str, ...]] = (
    "IDENTITY",
    "INFRASTRUCTURE",
    "FINANCIAL",
    "TRADING",
    "RISK",
    "GOVERNANCE",
    "DUE_DILIGENCE",
    "TRANSPARENCY",
    "INTEGRITY",
    "COMPLIANCE",
    "REPUTATION",
)

METHODOLOGY_VERSION: Final[str] = "TI-ELITE-V2-STATE-1.0"
STATE_SELECTION_RULE_VERSION: Final[str] = "1.0"

PILLAR_ANALYTICS_OWNERS: Final[dict[str, tuple[str, ...]]] = {
    "IDENTITY": ("DAS",),
    "INFRASTRUCTURE": ("DAS",),
    "FINANCIAL": ("DAS",),
    "TRADING": ("TPS", "DAS"),
    "RISK": ("TPS", "DAS"),
    "GOVERNANCE": ("DAS",),
    "DUE_DILIGENCE": ("DAS",),
    "TRANSPARENCY": ("DAS",),
    "INTEGRITY": ("DAS",),
    "COMPLIANCE": ("DAS",),
    "REPUTATION": ("DAS",),
}

CURRENT_SNAPSHOT_STATES: Final[frozenset[str]] = frozenset({"CURRENT"})
BLOCKING_SNAPSHOT_STATES: Final[frozenset[str]] = frozenset(
    {"MISSING", "PROJECTION_ERROR", "UNRESOLVED"}
)
STALE_SNAPSHOT_STATES: Final[frozenset[str]] = frozenset({"STALE"})

BLOCKING_VERIFICATION_STATES: Final[frozenset[str]] = frozenset(
    {"BLOCKED", "INCONCLUSIVE", "INSUFFICIENT"}
)
LIMITING_VERIFICATION_STATES: Final[frozenset[str]] = frozenset(
    {"LIMITED", "LIMITED_OR_CONDITIONAL", "CONDITIONAL"}
)
DEVELOPING_VERIFICATION_STATES: Final[frozenset[str]] = frozenset(
    {"ESTABLISHMENT_READY", "DEVELOPING", "REVIEW", "PENDING"}
)
ESTABLISHED_VERIFICATION_STATES: Final[frozenset[str]] = frozenset(
    {"VERIFIED", "SUPPORTED", "ESTABLISHED"}
)

BLOCKING_VERIFICATION_BANDS: Final[frozenset[str]] = frozenset(
    {"BLOCKED", "INCONCLUSIVE", "INSUFFICIENT"}
)
LIMITING_VERIFICATION_BANDS: Final[frozenset[str]] = frozenset(
    {"LIMITED", "LIMITED_OR_CONDITIONAL", "CONDITIONAL"}
)
DEVELOPING_VERIFICATION_BANDS: Final[frozenset[str]] = frozenset(
    {"DEVELOPING", "REVIEW", "PENDING", "ESTABLISHMENT_READY"}
)
ESTABLISHED_VERIFICATION_BANDS: Final[frozenset[str]] = frozenset(
    {"VERIFIED", "SUPPORTED", "ESTABLISHED", "STRONG", "ACCEPTABLE"}
)

STATE_ORDER: Final[dict[str, int]] = {
    "NOT_ESTABLISHED": 0,
    "DEVELOPING": 1,
    "LIMITED": 2,
    "SUPPORTED": 3,
    "ESTABLISHED": 4,
    "INSUFFICIENT": -1,
}


def classify_pillar_posture(
    *,
    snapshot_state: str | None,
    verification_state: str | None,
    verification_band: str | None,
) -> tuple[str, str, tuple[str, ...]]:
    """Classify one canonical claim's TI pillar posture using the existing TI rules.

    This is a reuse of the established TI posture methodology, not a new
    workspace-level scoring rule. Workspace monitoring applies this function
    independently to each claim/version and then reports distributions.
    """
    snapshot = str(snapshot_state or "UNRESOLVED").strip().upper()
    v_state = str(verification_state or "NOT_REPORTED").strip().upper()
    v_band = str(verification_band or "NOT_REPORTED").strip().upper()
    limitations: list[str] = []

    if snapshot in BLOCKING_SNAPSHOT_STATES:
        posture = "INSUFFICIENT"
        limitations.append(f"Snapshot state is {snapshot}.")
    elif snapshot in STALE_SNAPSHOT_STATES:
        posture = "LIMITED"
        limitations.append("Required lower-pillar snapshot is stale.")
    elif v_state in BLOCKING_VERIFICATION_STATES or v_band in BLOCKING_VERIFICATION_BANDS:
        posture = "INSUFFICIENT"
        limitations.append(f"Verification posture is {v_state or v_band}.")
    elif v_state in LIMITING_VERIFICATION_STATES or v_band in LIMITING_VERIFICATION_BANDS:
        posture = "LIMITED"
        limitations.append(f"Verification posture is limited or conditional ({v_state or v_band}).")
    elif v_state in DEVELOPING_VERIFICATION_STATES or v_band in DEVELOPING_VERIFICATION_BANDS:
        posture = "DEVELOPING"
    elif v_state in ESTABLISHED_VERIFICATION_STATES or v_band in ESTABLISHED_VERIFICATION_BANDS:
        posture = "ESTABLISHED"
    else:
        posture = "DEVELOPING"
        limitations.append("Verification state is not yet classifiable as established.")

    if snapshot not in CURRENT_SNAPSHOT_STATES:
        dependency_health = snapshot
    elif posture == "INSUFFICIENT":
        dependency_health = "VERIFICATION_BLOCKED"
    elif posture == "LIMITED":
        dependency_health = "CURRENT_LIMITED"
    elif posture == "DEVELOPING":
        dependency_health = "CURRENT_DEVELOPING"
    else:
        dependency_health = "CURRENT_ESTABLISHED"

    return posture, dependency_health, tuple(limitations)
