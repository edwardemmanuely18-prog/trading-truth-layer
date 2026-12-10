from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass(slots=True, frozen=True)
class VerificationSnapshot:
    """
    Immutable, request-ready TVS input snapshot.

    The snapshot is intentionally detached from ORM/session objects. Provider
    acquisition and Evidence Registry own creation of the raw evidence set;
    TVS consumes this bounded snapshot.
    """

    claim_schema_id: int
    workspace_id: int
    claim: Any
    workspace: Any
    registry_context: Mapping[str, Any]
    created_at: float
    source_snapshot_id: str | None = None
    normalized_calculation_context: Any | None = None
    tps_performance: Any | None = None
    das_result: Any | None = None
    evidence_reasoning_context: Any | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class RuntimeMeasurement:
    context_build_seconds: float
    tvs_compute_seconds: float
    total_seconds: float
    passed_subsecond_gate: bool
    cache_hit: bool


@dataclass(slots=True, frozen=True)
class RuntimeVerificationResult:
    certificate: Any
    measurement: RuntimeMeasurement
