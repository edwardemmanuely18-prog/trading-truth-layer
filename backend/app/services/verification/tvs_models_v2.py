from __future__ import annotations

"""
Trading Truth Layer
TVS V2 canonical contracts.

Verification is evidence-context driven. Numeric compatibility metrics are
projections; the governed verification state is explicit and explainable.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(slots=True)
class TVSComponentV2:
    name: str
    state: str
    observed: bool
    score: float | None = None
    reason: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class TVSVerificationResultV2:
    scope: str
    workspace_id: int
    claim_id: int | None
    evaluation_id: str
    generated_at: datetime
    tvs_version: str

    verification_status: str
    verification_band: str
    verification_score: float | None

    evidence_state: str
    authority_state: str
    coverage_state: str
    independence_state: str
    reconciliation_state: str
    freshness_state: str
    integrity_state: str

    components: dict[str, TVSComponentV2] = field(default_factory=dict)

    warnings: list[str] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    decision: str = "NO_DECISION"

    evidence_profile: dict[str, Any] = field(default_factory=dict)
    performance_metrics: dict[str, Any] = field(default_factory=dict)
    temporal_context: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            name: getattr(self, name)
            for name in self.__dataclass_fields__
        }
