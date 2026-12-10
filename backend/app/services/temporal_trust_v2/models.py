from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class TemporalDependency:
    workspace_id: int
    claim_id: int
    version_number: int
    dependency_type: str
    dependency_key: str
    calculation_run_id: str | None = None
    snapshot_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TemporalChangeEvent:
    event_id: str
    workspace_id: int
    event_type: str
    source_type: str
    dependency_key: str
    materiality: str
    effective_at: str
    observed_at: str
    source_reference: str | None = None
    actor_id: str | None = None
    before_state: Mapping[str, Any] = field(default_factory=dict)
    after_state: Mapping[str, Any] = field(default_factory=dict)
    payload_hash: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RevalidationRequest:
    request_id: str
    event_id: str
    workspace_id: int
    claim_id: int
    version_number: int
    scope: str
    status: str
    reasons: tuple[str, ...] = ()
    created_at: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
    completed_at: str | None = None
    scope_key: str | None = None


@dataclass(frozen=True, slots=True)
class TemporalClaimState:
    workspace_id: int
    claim_id: int
    version_number: int
    current_state: str = "CURRENT"
    revalidation_required: bool = False
    stale_since: str | None = None
    last_event_id: str | None = None
    reasons: tuple[str, ...] = ()
    updated_at: str | None = None


@dataclass(frozen=True, slots=True)
class TemporalStateTransition:
    """In-memory transition emitted when a material temporal event changes claim state."""

    workspace_id: int
    claim_id: int
    version_number: int
    previous_state: str
    current_state: str
    event_id: str
    effective_at: str
    changed: bool
    revalidation_required: bool
    reason: str
    scope: str
    affected_pillars: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RevalidationPlan:
    """Deterministic minimum revalidation scope derived from one event family."""

    trigger_family: str
    minimum_scope: str
    materiality: str
    affected_pillars: tuple[str, ...] = ()
    rationale: str = ""


@dataclass(frozen=True, slots=True)
class TemporalEventResult:
    event: TemporalChangeEvent
    affected_claims: tuple[RevalidationRequest, ...] = ()
    state_updates: tuple[TemporalClaimState, ...] = ()
    transitions: tuple[TemporalStateTransition, ...] = ()
    plans: tuple[RevalidationPlan, ...] = ()
    materiality_requires_revalidation: bool = False


@dataclass(frozen=True, slots=True)
class TemporalTrustSnapshot:
    claim_id: int
    version_number: int
    current_state: str
    # None means the authoritative temporal state has not established a determination.
    revalidation_required: bool | None
    stale_since: str | None
    last_event_id: str | None
    reasons: tuple[str, ...] = ()
    open_requests: tuple[RevalidationRequest, ...] = ()
