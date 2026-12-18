from __future__ import annotations

"""Shared Canonical Event Intelligence V2 contracts.

An event is an occurrence or asserted occurrence. It is not a claim, source
record, evidence object or IIS case. Those objects attach through explicit,
workspace-scoped relationships.
"""

from datetime import date, datetime, timezone
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.subject_pillar_profile_v2 import CanonicalObjectReference


EVENT_INTELLIGENCE_CONTRACT_VERSION = "TTL-CANONICAL-EVENT-1.0"

OccurrenceStatus = Literal["OBSERVED", "REPORTED", "ASSERTED", "INFERRED", "UNRESOLVED"]
EventTimePrecision = Literal["INSTANT", "DATE_ONLY", "INTERVAL", "UNKNOWN"]
EventIdentityBasis = Literal["SOURCE_NATIVE_ID"]
EventIdentityState = Literal["RESOLVED", "CANDIDATE", "DISPUTED", "SUPERSEDED"]
SourceEpistemicStatus = Literal[
    "OBSERVED_IN_SOURCE",
    "REPORTED_BY_SOURCE",
    "CORROBORATED",
    "CONFLICTED",
    "NOT_ESTABLISHED",
]
EventRelationshipState = Literal["ACTIVE", "ENDED", "REVOKED", "SUPERSEDED"]
IdentityDecision = Literal["SAME_OCCURRENCE", "DISTINCT_OCCURRENCES", "UNRESOLVED"]
IdentityDecisionState = Literal["PROPOSED", "APPROVED", "REJECTED", "REVOKED"]


class EventContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


def _require_aware(value: datetime | None, field_name: str) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must include an explicit timezone offset.")
    return value.astimezone(timezone.utc)


class CanonicalEventIdentity(EventContractModel):
    contract_version: Literal["TTL-CANONICAL-EVENT-1.0"] = EVENT_INTELLIGENCE_CONTRACT_VERSION
    workspace_id: int = Field(ge=1)
    event_reference: CanonicalObjectReference
    event_type: str = Field(min_length=2, max_length=96)
    title: str = Field(min_length=1, max_length=512)
    description: str | None = Field(default=None, max_length=4000)
    occurrence_status: OccurrenceStatus
    identity_basis: EventIdentityBasis = "SOURCE_NATIVE_ID"
    identity_state: EventIdentityState = "RESOLVED"
    source_identity_reference: CanonicalObjectReference
    source_event_id: str = Field(min_length=1, max_length=512)
    time_precision: EventTimePrecision = "UNKNOWN"
    occurred_at: datetime | None = None
    occurrence_date: date | None = None
    period_start: datetime | None = None
    period_end: datetime | None = None
    source_timezone: str | None = Field(default=None, max_length=96)
    created_at: datetime
    updated_at: datetime | None = None

    @field_validator(
        "occurred_at", "period_start", "period_end", "created_at", "updated_at",
        mode="after",
    )
    @classmethod
    def require_explicit_datetime_timezone(cls, value: datetime | None, info):
        return _require_aware(value, info.field_name)

    @field_validator("event_type")
    @classmethod
    def normalize_event_type(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("source_timezone")
    @classmethod
    def validate_source_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("source_timezone must be a valid IANA timezone.") from exc
        return value

    @model_validator(mode="after")
    def validate_event_identity_and_time(self):
        if self.event_reference.workspace_id != self.workspace_id:
            raise ValueError("Event reference must belong to the event workspace.")
        if self.event_reference.owner_domain.upper() != "EVENT_INTELLIGENCE":
            raise ValueError("Canonical event reference must be owned by EVENT_INTELLIGENCE.")
        if self.event_reference.object_type.upper() != "CANONICAL_EVENT":
            raise ValueError("Canonical event reference object_type must be CANONICAL_EVENT.")
        try:
            if str(UUID(self.event_reference.canonical_id)) != self.event_reference.canonical_id.lower():
                raise ValueError
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValueError("Canonical event reference canonical_id must be a UUID.") from exc

        if self.time_precision == "INSTANT":
            if self.occurred_at is None or self.occurrence_date is not None or self.period_start is not None or self.period_end is not None:
                raise ValueError("INSTANT events require only occurred_at as their occurrence-time value.")
        elif self.time_precision == "DATE_ONLY":
            if self.occurrence_date is None or any((self.occurred_at, self.period_start, self.period_end)):
                raise ValueError("DATE_ONLY events require occurrence_date and cannot be promoted to an instant.")
        elif self.time_precision == "INTERVAL":
            if self.period_start is None or self.period_end is None or self.occurred_at is not None or self.occurrence_date is not None:
                raise ValueError("INTERVAL events require period_start and period_end without a point timestamp.")
            if self.period_start >= self.period_end:
                raise ValueError("Event period_start must be earlier than period_end.")
        elif any((self.occurred_at, self.occurrence_date, self.period_start, self.period_end)):
            raise ValueError("UNKNOWN event time precision cannot carry an occurrence-time value.")

        if self.identity_basis != "SOURCE_NATIVE_ID":
            raise ValueError("Canonical event rows retain their immutable source-native identity; cross-source matching belongs in adjudication records.")
        if self.source_identity_reference.workspace_id != self.workspace_id:
            raise ValueError("Event source identity reference must belong to the event workspace.")
        if not self.source_event_id.strip():
            raise ValueError("Canonical events require an exact source-native event ID.")
        if self.updated_at and self.updated_at < self.created_at:
            raise ValueError("updated_at cannot precede created_at.")
        return self


class EventSourceObservation(EventContractModel):
    observation_id: UUID
    workspace_id: int = Field(ge=1)
    event_reference: CanonicalObjectReference
    source_reference: CanonicalObjectReference
    source_domain: str = Field(min_length=2, max_length=96)
    source_event_id: str | None = Field(default=None, max_length=512)
    observation_idempotency_key: str = Field(min_length=8, max_length=256)
    event_type: str = Field(min_length=2, max_length=96)
    epistemic_status: SourceEpistemicStatus
    time_precision: EventTimePrecision
    source_event_time: datetime | None = None
    source_event_date: date | None = None
    source_period_start: datetime | None = None
    source_period_end: datetime | None = None
    source_timezone: str | None = Field(default=None, max_length=96)
    source_published_at: datetime | None = None
    source_available_at: datetime | None = None
    source_observed_at: datetime | None = None
    source_vintage: str | None = Field(default=None, max_length=256)
    source_vintage_date: date | None = None
    acquired_at: datetime | None = None
    ingested_at: datetime
    source_hash: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    limitations: tuple[str, ...] = Field(default=(), max_length=100)

    @field_validator("event_type")
    @classmethod
    def normalize_observation_event_type(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("source_domain")
    @classmethod
    def normalize_observation_source_domain(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator(
        "source_event_time", "source_period_start", "source_period_end",
        "source_published_at", "source_available_at", "source_observed_at",
        "acquired_at", "ingested_at",
        mode="after",
    )
    @classmethod
    def require_explicit_source_timestamp(cls, value: datetime | None, info):
        return _require_aware(value, info.field_name)

    @field_validator("source_timezone")
    @classmethod
    def validate_observation_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("source_timezone must be a valid IANA timezone.") from exc
        return value

    @model_validator(mode="after")
    def validate_observation_scope_and_time(self):
        if self.event_reference.workspace_id != self.workspace_id:
            raise ValueError("Event source observation event reference must belong to its workspace.")
        if self.event_reference.owner_domain.upper() != "EVENT_INTELLIGENCE" or self.event_reference.object_type.upper() != "CANONICAL_EVENT":
            raise ValueError("Event source observation must reference a canonical EVENT_INTELLIGENCE event.")
        try:
            if str(UUID(self.event_reference.canonical_id)) != self.event_reference.canonical_id.lower():
                raise ValueError
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValueError("Event source observation event reference canonical_id must be a UUID.") from exc
        if self.source_reference.workspace_id != self.workspace_id:
            raise ValueError("Event source reference must belong to its workspace.")
        if self.source_domain.strip().upper() != self.source_reference.owner_domain.strip().upper():
            raise ValueError("source_domain must match the source reference owner_domain.")
        if self.time_precision == "INSTANT":
            if self.source_event_time is None or any((self.source_event_date, self.source_period_start, self.source_period_end)):
                raise ValueError("INSTANT source observations require source_event_time only.")
        elif self.time_precision == "DATE_ONLY":
            if self.source_event_date is None or any((self.source_event_time, self.source_period_start, self.source_period_end)):
                raise ValueError("DATE_ONLY source observations require source_event_date, not a synthetic instant.")
        elif self.time_precision == "INTERVAL":
            if self.source_period_start is None or self.source_period_end is None or any((self.source_event_time, self.source_event_date)):
                raise ValueError("INTERVAL source observations require both interval boundaries.")
            if self.source_period_start >= self.source_period_end:
                raise ValueError("Source observation period_start must be earlier than period_end.")
        elif any((self.source_event_time, self.source_event_date, self.source_period_start, self.source_period_end)):
            raise ValueError("UNKNOWN source time precision cannot carry a source event-time value.")
        if self.source_available_at and self.source_published_at and self.source_available_at < self.source_published_at:
            raise ValueError("source_available_at cannot precede source_published_at.")
        if self.acquired_at and self.acquired_at > self.ingested_at:
            raise ValueError("ingested_at cannot precede acquired_at.")
        return self


_RELATIONSHIP_TARGETS: dict[str, frozenset[str]] = {
    "INVOLVES_SUBJECT": frozenset({"INSTITUTION", "FUND", "STRATEGY", "ACCOUNT"}),
    "AFFECTS_SUBJECT": frozenset({"INSTITUTION", "FUND", "STRATEGY", "ACCOUNT"}),
    "CLAIM_ASSERTS_EVENT": frozenset({"CLAIM"}),
    "CLAIM_REFERENCES_EVENT": frozenset({"CLAIM"}),
    "CLASSIFIED_UNDER_PILLAR": frozenset({"TRUST_PILLAR"}),
    "SUPPORTED_BY_EVIDENCE": frozenset({"CANONICAL_EVIDENCE"}),
    "CONTRADICTED_BY_EVIDENCE": frozenset({"CANONICAL_EVIDENCE"}),
    "CORROBORATED_BY_EVIDENCE": frozenset({"CANONICAL_EVIDENCE"}),
    "EXAMINED_BY_IIS_CASE": frozenset({"INVESTIGATION"}),
    "CONTEXTUALIZED_BY_MARKET": frozenset({"MARKET_CONTEXT"}),
    "RELATED_TO_EVENT": frozenset({"CANONICAL_EVENT"}),
}
_RELATIONSHIP_BASIS = frozenset({
    "EXACT_CANONICAL_REFERENCE",
    "EXACT_CLAIM_SCOPE",
    "EXACT_SOURCE_LINEAGE",
    "GOVERNED_ADJUDICATION",
    "HUMAN_REVIEW",
    "SOURCE_REPORTED_LINK",
})
_LOWER_PILLARS = frozenset({
    "IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING", "RISK",
    "GOVERNANCE", "DUE_DILIGENCE", "TRANSPARENCY", "INTEGRITY",
    "COMPLIANCE", "REPUTATION",
})


class EventRelationship(EventContractModel):
    relationship_id: UUID
    supersedes_relationship_id: UUID | None = None
    workspace_id: int = Field(ge=1)
    event_reference: CanonicalObjectReference
    relationship_type: Literal[
        "INVOLVES_SUBJECT",
        "AFFECTS_SUBJECT",
        "CLAIM_ASSERTS_EVENT",
        "CLAIM_REFERENCES_EVENT",
        "CLASSIFIED_UNDER_PILLAR",
        "SUPPORTED_BY_EVIDENCE",
        "CONTRADICTED_BY_EVIDENCE",
        "CORROBORATED_BY_EVIDENCE",
        "EXAMINED_BY_IIS_CASE",
        "CONTEXTUALIZED_BY_MARKET",
        "RELATED_TO_EVENT",
    ]
    target_reference: CanonicalObjectReference
    relationship_state: EventRelationshipState = "ACTIVE"
    effective_from: datetime
    effective_to: datetime | None = None
    basis: str
    source_reference: CanonicalObjectReference | None = None
    limitations: tuple[str, ...] = Field(default=(), max_length=50)

    @field_validator("effective_from", "effective_to", mode="after")
    @classmethod
    def require_aware_relationship_time(cls, value: datetime | None, info):
        return _require_aware(value, info.field_name)

    @model_validator(mode="after")
    def validate_relationship_contract(self):
        if self.supersedes_relationship_id == self.relationship_id:
            raise ValueError("A relationship revision cannot supersede itself.")
        if self.event_reference.workspace_id != self.workspace_id:
            raise ValueError("Event relationship event reference must belong to its workspace.")
        if self.target_reference.workspace_id != self.workspace_id:
            raise ValueError("Event relationship target reference must belong to its workspace.")
        if self.event_reference.owner_domain.upper() != "EVENT_INTELLIGENCE" or self.event_reference.object_type.upper() != "CANONICAL_EVENT":
            raise ValueError("Event relationship source must be a canonical EVENT_INTELLIGENCE event.")
        try:
            if str(UUID(self.event_reference.canonical_id)) != self.event_reference.canonical_id.lower():
                raise ValueError
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValueError("Event relationship event reference canonical_id must be a UUID.") from exc
        expected_targets = _RELATIONSHIP_TARGETS[self.relationship_type]
        target_type = self.target_reference.object_type.upper()
        target_owner = self.target_reference.owner_domain.upper()
        if target_type not in expected_targets:
            raise ValueError(
                f"{self.relationship_type} requires target object_type in {sorted(expected_targets)}."
            )
        allowed_owners: dict[str, frozenset[str]] = {
            "INVOLVES_SUBJECT": frozenset({"PTL_SUBJECT_REGISTRY", "IEC_INSTITUTIONAL_PROFILE", "INSTITUTIONAL_SOURCE_TOPOLOGY"}),
            "AFFECTS_SUBJECT": frozenset({"PTL_SUBJECT_REGISTRY", "IEC_INSTITUTIONAL_PROFILE", "INSTITUTIONAL_SOURCE_TOPOLOGY"}),
            "CLAIM_ASSERTS_EVENT": frozenset({"CLAIM_OPERATIONS"}),
            "CLAIM_REFERENCES_EVENT": frozenset({"CLAIM_OPERATIONS"}),
            "CLASSIFIED_UNDER_PILLAR": frozenset({"CLAIM_OPERATIONS"}),
            "SUPPORTED_BY_EVIDENCE": frozenset({"EVIDENCE_REGISTRY"}),
            "CONTRADICTED_BY_EVIDENCE": frozenset({"EVIDENCE_REGISTRY"}),
            "CORROBORATED_BY_EVIDENCE": frozenset({"EVIDENCE_REGISTRY"}),
            "EXAMINED_BY_IIS_CASE": frozenset({"INVESTIGATION_CENTER"}),
            "CONTEXTUALIZED_BY_MARKET": frozenset({"MARKET_ENVIRONMENT"}),
            "RELATED_TO_EVENT": frozenset({"EVENT_INTELLIGENCE"}),
        }
        if target_owner not in allowed_owners[self.relationship_type]:
            raise ValueError(
                f"{self.relationship_type} requires target owner_domain in "
                f"{sorted(allowed_owners[self.relationship_type])}."
            )
        if self.relationship_type in {"INVOLVES_SUBJECT", "AFFECTS_SUBJECT"}:
            expected_owner = {
                "ACCOUNT": "INSTITUTIONAL_SOURCE_TOPOLOGY",
                "INSTITUTION": "IEC_INSTITUTIONAL_PROFILE",
                "FUND": "PTL_SUBJECT_REGISTRY",
                "STRATEGY": "PTL_SUBJECT_REGISTRY",
            }[target_type]
            if target_owner != expected_owner:
                raise ValueError(
                    f"{self.relationship_type} requires {expected_owner} for {target_type}."
                )
        if self.relationship_type == "CLASSIFIED_UNDER_PILLAR":
            pillar_code = self.target_reference.canonical_id.strip().upper()
            if pillar_code not in _LOWER_PILLARS:
                raise ValueError("Events can be classified under pillars 1–11; pillar 12 is synthesis-only.")
        if self.relationship_type == "RELATED_TO_EVENT":
            if self.target_reference.owner_domain.upper() != "EVENT_INTELLIGENCE":
                raise ValueError("RELATED_TO_EVENT target must be owned by EVENT_INTELLIGENCE.")
            try:
                if str(UUID(self.target_reference.canonical_id)) != self.target_reference.canonical_id.lower():
                    raise ValueError
            except (TypeError, ValueError, AttributeError) as exc:
                raise ValueError("RELATED_TO_EVENT target canonical_id must be a UUID.") from exc
            if self.target_reference.canonical_id == self.event_reference.canonical_id:
                raise ValueError("A canonical event cannot be related to itself.")
        if self.source_reference and self.source_reference.workspace_id != self.workspace_id:
            raise ValueError("Relationship source provenance must belong to its workspace.")
        normalized_basis = self.basis.strip().upper()
        if normalized_basis not in _RELATIONSHIP_BASIS:
            raise ValueError("Unsupported event relationship basis.")
        if self.effective_to and self.effective_to <= self.effective_from:
            raise ValueError("Relationship effective_to must be later than effective_from.")
        if self.relationship_state == "ENDED" and self.effective_to is None:
            raise ValueError("ENDED event relationships require effective_to.")
        return self


class EventIdentityAdjudication(EventContractModel):
    adjudication_id: UUID
    supersedes_adjudication_id: UUID | None = None
    workspace_id: int = Field(ge=1)
    left_event_reference: CanonicalObjectReference
    right_event_reference: CanonicalObjectReference
    decision: IdentityDecision
    decision_state: IdentityDecisionState = "PROPOSED"
    canonical_event_reference: CanonicalObjectReference | None = None
    basis: Literal[
        "SOURCE_CROSSWALK",
        "AUTHORITATIVE_REFERENCE",
        "HUMAN_REVIEW",
        "INDEPENDENT_CORROBORATION",
    ]
    rationale: str = Field(min_length=12, max_length=4000)
    decided_at: datetime | None = None
    adjudicator_reference: CanonicalObjectReference | None = None

    @field_validator("decided_at", mode="after")
    @classmethod
    def require_aware_decision_time(cls, value: datetime | None):
        return _require_aware(value, "decided_at")

    @model_validator(mode="after")
    def validate_adjudication_contract(self):
        if self.supersedes_adjudication_id == self.adjudication_id:
            raise ValueError("An adjudication revision cannot supersede itself.")
        for reference in (self.left_event_reference, self.right_event_reference):
            if reference.workspace_id != self.workspace_id:
                raise ValueError("Both event identity references must belong to the adjudication workspace.")
            if reference.owner_domain.upper() != "EVENT_INTELLIGENCE" or reference.object_type.upper() != "CANONICAL_EVENT":
                raise ValueError("Event identity adjudication accepts canonical event references only.")
            try:
                if str(UUID(reference.canonical_id)) != reference.canonical_id.lower():
                    raise ValueError
            except (TypeError, ValueError, AttributeError) as exc:
                raise ValueError("Event identity references must use canonical UUIDs.") from exc
        if self.left_event_reference.canonical_id == self.right_event_reference.canonical_id:
            raise ValueError("An event identity adjudication requires two distinct event identities.")
        if self.adjudicator_reference and self.adjudicator_reference.workspace_id != self.workspace_id:
            raise ValueError("Adjudicator reference must belong to the adjudication workspace.")
        if self.canonical_event_reference:
            if self.canonical_event_reference.workspace_id != self.workspace_id:
                raise ValueError("Canonical event reference must belong to the adjudication workspace.")
            if self.canonical_event_reference.owner_domain.upper() != "EVENT_INTELLIGENCE" or self.canonical_event_reference.object_type.upper() != "CANONICAL_EVENT":
                raise ValueError("Canonical adjudication result must reference an EVENT_INTELLIGENCE canonical event.")
            try:
                if str(UUID(self.canonical_event_reference.canonical_id)) != self.canonical_event_reference.canonical_id.lower():
                    raise ValueError
            except (TypeError, ValueError, AttributeError) as exc:
                raise ValueError("Canonical adjudication result must use a canonical event UUID.") from exc
        if self.decision_state in {"APPROVED", "REJECTED", "REVOKED"} and (
            self.decided_at is None or self.adjudicator_reference is None
        ):
            raise ValueError("Final event identity adjudications require a timestamp and adjudicator reference.")
        if self.decision_state == "APPROVED" and self.decision == "SAME_OCCURRENCE" and self.canonical_event_reference is None:
            raise ValueError("Approved SAME_OCCURRENCE adjudications require an explicit canonical event reference.")
        if self.canonical_event_reference is not None and not (
            self.decision_state == "APPROVED" and self.decision == "SAME_OCCURRENCE"
        ):
            raise ValueError("Only approved SAME_OCCURRENCE adjudications may designate a canonical event reference.")
        if self.canonical_event_reference and self.canonical_event_reference.canonical_id not in {
            self.left_event_reference.canonical_id,
            self.right_event_reference.canonical_id,
        }:
            raise ValueError("Canonical adjudication result must select one of the adjudicated event identities.")
        return self


__all__ = [
    "EVENT_INTELLIGENCE_CONTRACT_VERSION",
    "CanonicalEventIdentity",
    "EventSourceObservation",
    "EventRelationship",
    "EventIdentityAdjudication",
]
