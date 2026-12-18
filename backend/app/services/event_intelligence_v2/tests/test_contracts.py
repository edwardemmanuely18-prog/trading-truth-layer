from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import pytest
from pydantic import ValidationError

from app.schemas.subject_pillar_profile_v2 import CanonicalObjectReference
from app.schemas.event_intelligence_v2 import (
    CanonicalEventIdentity,
    EventIdentityAdjudication,
    EventRelationship,
    EventSourceObservation,
)
from app.services.event_intelligence_v2.identity import (
    source_event_identity_fingerprint,
    source_observation_fingerprint,
)


def _ref(
    *,
    workspace_id=41,
    owner_domain="EVENT_INTELLIGENCE",
    object_type="CANONICAL_EVENT",
    canonical_id="event-001",
    version=None,
    snapshot_id=None,
):
    if owner_domain.upper() == "EVENT_INTELLIGENCE" and object_type.upper() == "CANONICAL_EVENT":
        try:
            canonical_id = str(UUID(str(canonical_id)))
        except (TypeError, ValueError):
            canonical_id = str(uuid5(NAMESPACE_URL, f"ttl-test-event:{workspace_id}:{canonical_id}"))
    return CanonicalObjectReference(
        workspace_id=workspace_id,
        owner_domain=owner_domain,
        object_type=object_type,
        canonical_id=canonical_id,
        version=version,
        snapshot_id=snapshot_id,
    )


def _event(**overrides):
    payload = {
        "workspace_id": 41,
        "event_reference": _ref(),
        "event_type": "TRADING_DRAWDOWN",
        "title": "Material drawdown event",
        "occurrence_status": "OBSERVED",
        "identity_basis": "SOURCE_NATIVE_ID",
        "source_identity_reference": _ref(
            owner_domain="BROKER_ADAPTER",
            object_type="SOURCE_RECORD",
            canonical_id="record-001",
        ),
        "source_event_id": "broker-event-001",
        "time_precision": "INSTANT",
        "occurred_at": datetime(2026, 12, 18, 8, tzinfo=timezone.utc),
        "created_at": datetime(2026, 12, 18, 9, tzinfo=timezone.utc),
    }
    payload.update(overrides)
    return payload


def _observation(**overrides):
    payload = {
        "observation_id": uuid4(),
        "workspace_id": 41,
        "event_reference": _ref(),
        "source_reference": _ref(
            owner_domain="BROKER_ADAPTER",
            object_type="SOURCE_RECORD",
            canonical_id="record-001",
        ),
        "source_domain": "BROKER_ADAPTER",
        "source_event_id": "broker-event-001",
        "observation_idempotency_key": "broker-event-observation-001",
        "event_type": "TRADING_DRAWDOWN",
        "epistemic_status": "OBSERVED_IN_SOURCE",
        "time_precision": "INSTANT",
        "source_event_time": datetime(2026, 12, 18, 8, tzinfo=timezone.utc),
        "source_published_at": datetime(2026, 12, 18, 8, 5, tzinfo=timezone.utc),
        "source_available_at": datetime(2026, 12, 18, 8, 5, tzinfo=timezone.utc),
        "source_observed_at": datetime(2026, 12, 18, 8, 6, tzinfo=timezone.utc),
        "acquired_at": datetime(2026, 12, 18, 8, 7, tzinfo=timezone.utc),
        "ingested_at": datetime(2026, 12, 18, 8, 8, tzinfo=timezone.utc),
    }
    payload.update(overrides)
    return payload


def _relationship(**overrides):
    payload = {
        "relationship_id": uuid4(),
        "workspace_id": 41,
        "event_reference": _ref(),
        "relationship_type": "INVOLVES_SUBJECT",
        "target_reference": _ref(
            owner_domain="PTL_SUBJECT_REGISTRY",
            object_type="FUND",
            canonical_id="fund-001",
        ),
        "relationship_state": "ACTIVE",
        "effective_from": datetime(2026, 12, 1, tzinfo=timezone.utc),
        "basis": "EXACT_CANONICAL_REFERENCE",
    }
    payload.update(overrides)
    return payload


def test_canonical_event_requires_canonical_event_intelligence_reference():
    event = CanonicalEventIdentity.model_validate(_event())
    assert event.event_reference.owner_domain == "EVENT_INTELLIGENCE"
    assert event.event_reference.object_type == "CANONICAL_EVENT"


def test_canonical_event_rejects_cross_workspace_reference():
    with pytest.raises(ValidationError, match="Event reference must belong"):
        CanonicalEventIdentity.model_validate(_event(event_reference=_ref(workspace_id=42)))


def test_canonical_event_rejects_wrong_owner_domain():
    with pytest.raises(ValidationError, match="owned by EVENT_INTELLIGENCE"):
        CanonicalEventIdentity.model_validate(_event(event_reference=_ref(owner_domain="IIS")))


def test_canonical_event_requires_exact_source_native_identity():
    event = CanonicalEventIdentity.model_validate(_event())
    assert event.identity_basis == "SOURCE_NATIVE_ID"
    assert event.source_event_id == "broker-event-001"
    assert event.source_identity_reference.owner_domain == "BROKER_ADAPTER"


def test_canonical_event_rejects_cross_workspace_source_identity():
    with pytest.raises(ValidationError, match="source identity reference must belong"):
        CanonicalEventIdentity.model_validate(_event(
            source_identity_reference=_ref(
                workspace_id=42,
                owner_domain="BROKER_ADAPTER",
                object_type="SOURCE_RECORD",
                canonical_id="record-001",
            )
        ))


def test_canonical_event_rejects_non_native_identity_basis():
    with pytest.raises(ValidationError, match="Input should be 'SOURCE_NATIVE_ID'"):
        CanonicalEventIdentity.model_validate(_event(identity_basis="GOVERNED_CROSS_SOURCE_MATCH"))


def test_instant_event_requires_timezone_aware_occurrence_time():
    with pytest.raises(ValidationError, match="explicit timezone offset"):
        CanonicalEventIdentity.model_validate(_event(occurred_at=datetime(2026, 12, 18, 8)))


def test_date_only_event_is_not_promoted_to_an_instant():
    event = CanonicalEventIdentity.model_validate(_event(
        time_precision="DATE_ONLY",
        occurred_at=None,
        occurrence_date=date(2026, 12, 18),
    ))
    assert event.occurrence_date == date(2026, 12, 18)
    assert event.occurred_at is None


def test_date_only_event_rejects_synthetic_instant():
    with pytest.raises(ValidationError, match="cannot be promoted to an instant"):
        CanonicalEventIdentity.model_validate(_event(
            time_precision="DATE_ONLY",
            occurrence_date=date(2026, 12, 18),
        ))


def test_interval_event_requires_ordered_timezone_aware_boundaries():
    event = CanonicalEventIdentity.model_validate(_event(
        time_precision="INTERVAL",
        occurred_at=None,
        period_start=datetime(2026, 12, 18, 8, tzinfo=timezone.utc),
        period_end=datetime(2026, 12, 18, 9, tzinfo=timezone.utc),
    ))
    assert event.period_end > event.period_start


def test_interval_event_rejects_reversed_boundaries():
    with pytest.raises(ValidationError, match="earlier than period_end"):
        CanonicalEventIdentity.model_validate(_event(
            time_precision="INTERVAL",
            occurred_at=None,
            period_start=datetime(2026, 12, 18, 9, tzinfo=timezone.utc),
            period_end=datetime(2026, 12, 18, 8, tzinfo=timezone.utc),
        ))


def test_unknown_event_time_precision_cannot_carry_guessed_time():
    with pytest.raises(ValidationError, match="UNKNOWN event time precision"):
        CanonicalEventIdentity.model_validate(_event(time_precision="UNKNOWN"))


def test_source_observation_preserves_each_time_axis():
    observation = EventSourceObservation.model_validate(_observation())
    assert observation.source_event_time.hour == 8
    assert observation.source_published_at.minute == 5
    assert observation.source_available_at == observation.source_published_at
    assert observation.source_observed_at.minute == 6
    assert observation.acquired_at.minute == 7
    assert observation.ingested_at.minute == 8


def test_source_observation_rejects_cross_workspace_event_reference():
    with pytest.raises(ValidationError, match="event reference must belong"):
        EventSourceObservation.model_validate(_observation(event_reference=_ref(workspace_id=42)))


def test_source_observation_rejects_cross_workspace_source_reference():
    with pytest.raises(ValidationError, match="source reference must belong"):
        EventSourceObservation.model_validate(_observation(
            source_reference=_ref(
                workspace_id=42,
                owner_domain="BROKER_ADAPTER",
                object_type="SOURCE_RECORD",
                canonical_id="record-001",
            )
        ))


def test_source_observation_requires_exact_canonical_event_reference():
    with pytest.raises(ValidationError, match="must reference a canonical EVENT_INTELLIGENCE event"):
        EventSourceObservation.model_validate(_observation(
            event_reference=_ref(
                owner_domain="IIS",
                object_type="INVESTIGATION",
                canonical_id="case-001",
            )
        ))


def test_source_domain_must_match_source_reference_owner():
    with pytest.raises(ValidationError, match="source_domain must match"):
        EventSourceObservation.model_validate(_observation(source_domain="OTHER_SOURCE"))


def test_date_only_source_observation_does_not_accept_event_instant():
    with pytest.raises(ValidationError, match="require source_event_date"):
        EventSourceObservation.model_validate(_observation(
            time_precision="DATE_ONLY",
            source_event_date=date(2026, 12, 18),
        ))


def test_date_only_source_observation_keeps_calendar_date_only():
    observation = EventSourceObservation.model_validate(_observation(
        time_precision="DATE_ONLY",
        source_event_time=None,
        source_event_date=date(2026, 12, 18),
    ))
    assert observation.source_event_time is None
    assert observation.source_event_date == date(2026, 12, 18)


def test_source_availability_cannot_precede_publication():
    with pytest.raises(ValidationError, match="cannot precede source_published_at"):
        EventSourceObservation.model_validate(_observation(
            source_available_at=datetime(2026, 12, 18, 8, 4, tzinfo=timezone.utc),
        ))


def test_ingestion_cannot_precede_acquisition():
    with pytest.raises(ValidationError, match="cannot precede acquired_at"):
        EventSourceObservation.model_validate(_observation(
            ingested_at=datetime(2026, 12, 18, 8, 6, tzinfo=timezone.utc),
        ))


def test_source_event_fingerprint_is_deterministic_and_uses_exact_source_identity_only():
    kwargs = {
        "workspace_id": 41,
        "source_reference": _ref(
            owner_domain="BROKER_ADAPTER",
            object_type="SOURCE_RECORD",
            canonical_id="record-001",
        ),
        "source_event_id": "native-123",
    }
    first = source_event_identity_fingerprint(**kwargs)
    second = source_event_identity_fingerprint(**kwargs)
    assert first == second
    assert first.startswith("sha256:")
    assert len(first) == 71


def test_source_event_fingerprint_excludes_event_title_and_time_by_contract():
    # The identity function intentionally has no title or event-time arguments.
    import inspect

    parameters = set(inspect.signature(source_event_identity_fingerprint).parameters)
    assert "title" not in parameters
    assert "event_type" not in parameters
    assert "occurred_at" not in parameters


def test_source_event_fingerprint_isolated_by_workspace():
    reference = _ref(
        owner_domain="BROKER_ADAPTER",
        object_type="SOURCE_RECORD",
        canonical_id="record-001",
    )
    with pytest.raises(ValueError, match="does not match workspace_id"):
        source_event_identity_fingerprint(
            workspace_id=42,
            source_reference=reference,
            source_event_id="native-123",
        )


def test_source_event_fingerprint_changes_for_different_native_event_ids():
    reference = _ref(
        owner_domain="BROKER_ADAPTER",
        object_type="SOURCE_RECORD",
        canonical_id="record-001",
    )
    first = source_event_identity_fingerprint(
        workspace_id=41,
        source_reference=reference,
        source_event_id="native-123",
    )
    second = source_event_identity_fingerprint(
        workspace_id=41,
        source_reference=reference,
        source_event_id="native-124",
    )
    assert first != second


def test_observation_fingerprint_requires_explicit_idempotency_key():
    reference = _ref(
        owner_domain="BROKER_ADAPTER",
        object_type="SOURCE_RECORD",
        canonical_id="record-001",
    )
    first = source_observation_fingerprint(
        workspace_id=41,
        source_reference=reference,
        observation_idempotency_key="observation-0001",
    )
    second = source_observation_fingerprint(
        workspace_id=41,
        source_reference=reference,
        observation_idempotency_key="observation-0001",
    )
    assert first == second
    assert first.startswith("sha256:")


def test_event_relationship_rejects_self_supersession():
    relationship_id = uuid4()
    with pytest.raises(ValidationError, match="cannot supersede itself"):
        EventRelationship.model_validate(_relationship(
            relationship_id=relationship_id,
            supersedes_relationship_id=relationship_id,
        ))


def test_event_adjudication_rejects_self_supersession():
    adjudication_id = uuid4()
    left_id = str(uuid4())
    right_id = str(uuid4())
    payload = {
        "adjudication_id": adjudication_id,
        "supersedes_adjudication_id": adjudication_id,
        "workspace_id": 41,
        "left_event_reference": _ref(canonical_id=left_id),
        "right_event_reference": _ref(canonical_id=right_id),
        "decision": "UNRESOLVED",
        "decision_state": "PROPOSED",
        "basis": "HUMAN_REVIEW",
        "rationale": "These source records need additional reconciliation.",
    }
    with pytest.raises(ValidationError, match="cannot supersede itself"):
        EventIdentityAdjudication.model_validate(payload)


def test_event_relationship_allows_one_event_to_link_to_different_subjects():
    left = EventRelationship.model_validate(_relationship())
    right = EventRelationship.model_validate(_relationship(
        relationship_id=uuid4(),
        target_reference=_ref(
            owner_domain="PTL_SUBJECT_REGISTRY",
            object_type="STRATEGY",
            canonical_id="strategy-001",
        ),
    ))
    assert left.event_reference.canonical_id == right.event_reference.canonical_id
    assert left.target_reference.canonical_id != right.target_reference.canonical_id


def test_event_relationship_rejects_cross_workspace_target():
    with pytest.raises(ValidationError, match="target reference must belong"):
        EventRelationship.model_validate(_relationship(
            target_reference=_ref(
                workspace_id=42,
                owner_domain="PTL_SUBJECT_REGISTRY",
                object_type="FUND",
                canonical_id="fund-001",
            )
        ))


def test_event_relationship_target_type_is_checked_against_relationship():
    with pytest.raises(ValidationError, match="requires target object_type"):
        EventRelationship.model_validate(_relationship(
            relationship_type="CLAIM_ASSERTS_EVENT",
            target_reference=_ref(
                owner_domain="CLAIM_OPERATIONS",
                object_type="FUND",
                canonical_id="claim-001",
            ),
        ))


def test_event_relationship_cannot_classify_event_under_pillar_twelve():
    with pytest.raises(ValidationError, match="pillars 1–11"):
        EventRelationship.model_validate(_relationship(
            relationship_type="CLASSIFIED_UNDER_PILLAR",
            target_reference=_ref(
                owner_domain="CLAIM_OPERATIONS",
                object_type="TRUST_PILLAR",
                canonical_id="TRUST_INTELLIGENCE",
            ),
        ))


def test_event_relationship_allows_canonical_lower_pillar_classification():
    relationship = EventRelationship.model_validate(_relationship(
        relationship_type="CLASSIFIED_UNDER_PILLAR",
        target_reference=_ref(
            owner_domain="CLAIM_OPERATIONS",
            object_type="TRUST_PILLAR",
            canonical_id="TRADING",
        ),
    ))
    assert relationship.target_reference.canonical_id == "TRADING"


def test_event_relationship_rejects_naive_effective_timestamp():
    with pytest.raises(ValidationError, match="explicit timezone offset"):
        EventRelationship.model_validate(_relationship(
            effective_from=datetime(2026, 12, 1),
        ))


def test_ended_relationship_requires_end_timestamp():
    with pytest.raises(ValidationError, match="require effective_to"):
        EventRelationship.model_validate(_relationship(relationship_state="ENDED"))


def test_relationship_end_must_follow_start():
    with pytest.raises(ValidationError, match="later than effective_from"):
        EventRelationship.model_validate(_relationship(
            effective_to=datetime(2026, 11, 30, tzinfo=timezone.utc),
        ))


def test_related_event_cannot_link_event_to_itself():
    with pytest.raises(ValidationError, match="cannot be related to itself"):
        EventRelationship.model_validate(_relationship(
            relationship_type="RELATED_TO_EVENT",
            target_reference=_ref(),
        ))


def test_event_identity_adjudication_requires_two_distinct_event_ids():
    with pytest.raises(ValidationError, match="two distinct event identities"):
        EventIdentityAdjudication.model_validate({
            "adjudication_id": uuid4(),
            "workspace_id": 41,
            "left_event_reference": _ref(),
            "right_event_reference": _ref(),
            "decision": "SAME_OCCURRENCE",
            "basis": "HUMAN_REVIEW",
            "rationale": "The source records refer to the same occurrence.",
        })


def test_approved_identity_adjudication_requires_adjudicator_and_timestamp():
    with pytest.raises(ValidationError, match="require a timestamp and adjudicator"):
        EventIdentityAdjudication.model_validate({
            "adjudication_id": uuid4(),
            "workspace_id": 41,
            "left_event_reference": _ref(canonical_id="event-001"),
            "right_event_reference": _ref(canonical_id="event-002"),
            "decision": "SAME_OCCURRENCE",
            "decision_state": "APPROVED",
            "basis": "HUMAN_REVIEW",
            "rationale": "Both source records have been independently reconciled.",
        })


def test_approved_identity_adjudication_is_workspace_scoped():
    adjudication = EventIdentityAdjudication.model_validate({
        "adjudication_id": uuid4(),
        "workspace_id": 41,
        "left_event_reference": _ref(canonical_id="event-001"),
        "right_event_reference": _ref(canonical_id="event-002"),
        "decision": "SAME_OCCURRENCE",
        "decision_state": "APPROVED",
        "canonical_event_reference": _ref(canonical_id="event-001"),
        "basis": "HUMAN_REVIEW",
        "rationale": "Both source records have been independently reconciled.",
        "decided_at": datetime(2026, 12, 18, tzinfo=timezone.utc),
        "adjudicator_reference": _ref(
            owner_domain="TTL_AUTHORIZATION",
            object_type="GOVERNED_ACTOR",
            canonical_id="actor-001",
        ),
    })
    assert adjudication.decision_state == "APPROVED"


def test_identity_adjudication_rejects_cross_workspace_event():
    with pytest.raises(ValidationError, match="must belong to the adjudication workspace"):
        EventIdentityAdjudication.model_validate({
            "adjudication_id": uuid4(),
            "workspace_id": 41,
            "left_event_reference": _ref(canonical_id="event-001"),
            "right_event_reference": _ref(workspace_id=42, canonical_id="event-002"),
            "decision": "SAME_OCCURRENCE",
            "basis": "HUMAN_REVIEW",
            "rationale": "The source records may represent the same occurrence.",
        })


def test_approved_same_occurrence_requires_canonical_event_reference():
    with pytest.raises(ValidationError, match="require an explicit canonical event reference"):
        EventIdentityAdjudication.model_validate({
            "adjudication_id": uuid4(),
            "workspace_id": 41,
            "left_event_reference": _ref(canonical_id="event-001"),
            "right_event_reference": _ref(canonical_id="event-002"),
            "decision": "SAME_OCCURRENCE",
            "decision_state": "APPROVED",
            "basis": "HUMAN_REVIEW",
            "rationale": "Both source records have been independently reconciled.",
            "decided_at": datetime(2026, 12, 18, tzinfo=timezone.utc),
            "adjudicator_reference": _ref(
                owner_domain="TTL_AUTHORIZATION",
                object_type="GOVERNED_ACTOR",
                canonical_id="actor-001",
            ),
        })


def test_approved_same_occurrence_must_select_one_adjudicated_canonical_event():
    with pytest.raises(ValidationError, match="must select one of the adjudicated event identities"):
        EventIdentityAdjudication.model_validate({
            "adjudication_id": uuid4(),
            "workspace_id": 41,
            "left_event_reference": _ref(canonical_id="event-001"),
            "right_event_reference": _ref(canonical_id="event-002"),
            "decision": "SAME_OCCURRENCE",
            "decision_state": "APPROVED",
            "canonical_event_reference": _ref(canonical_id="event-003"),
            "basis": "HUMAN_REVIEW",
            "rationale": "Both source records have been independently reconciled.",
            "decided_at": datetime(2026, 12, 18, tzinfo=timezone.utc),
            "adjudicator_reference": _ref(
                owner_domain="TTL_AUTHORIZATION",
                object_type="GOVERNED_ACTOR",
                canonical_id="actor-001",
            ),
        })


def test_distinct_occurrence_decision_cannot_select_canonical_event():
    with pytest.raises(ValidationError, match="Only approved SAME_OCCURRENCE"):
        EventIdentityAdjudication.model_validate({
            "adjudication_id": uuid4(),
            "workspace_id": 41,
            "left_event_reference": _ref(canonical_id="event-001"),
            "right_event_reference": _ref(canonical_id="event-002"),
            "decision": "DISTINCT_OCCURRENCES",
            "decision_state": "APPROVED",
            "canonical_event_reference": _ref(canonical_id="event-001"),
            "basis": "HUMAN_REVIEW",
            "rationale": "These records describe distinct occurrences.",
            "decided_at": datetime(2026, 12, 18, tzinfo=timezone.utc),
            "adjudicator_reference": _ref(
                owner_domain="TTL_AUTHORIZATION",
                object_type="GOVERNED_ACTOR",
                canonical_id="actor-001",
            ),
        })

def test_source_event_fingerprint_is_stable_when_event_type_classification_changes():
    reference = _ref(
        owner_domain="BROKER_ADAPTER",
        object_type="SOURCE_RECORD",
        canonical_id="record-001",
    )
    first = source_event_identity_fingerprint(
        workspace_id=41,
        source_reference=reference,
        source_event_id="native-123",
    )
    second = source_event_identity_fingerprint(
        workspace_id=41,
        source_reference=reference,
        source_event_id="native-123",
    )
    assert first == second



def test_observation_fingerprint_changes_when_source_version_or_snapshot_changes():
    base = _ref(
        owner_domain="BROKER_ADAPTER",
        object_type="SOURCE_RECORD",
        canonical_id="record-001",
    )
    versioned = _ref(
        owner_domain="BROKER_ADAPTER",
        object_type="SOURCE_RECORD",
        canonical_id="record-001",
        version="v2",
        snapshot_id="snapshot-2026-12",
    )
    first = source_observation_fingerprint(
        workspace_id=41,
        source_reference=base,
        observation_idempotency_key="broker-observation-0001",
    )
    second = source_observation_fingerprint(
        workspace_id=41,
        source_reference=versioned,
        observation_idempotency_key="broker-observation-0001",
    )
    assert first != second
